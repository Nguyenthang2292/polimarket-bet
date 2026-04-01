"""
Web automation for I Ching form filling.
"""

import json
import logging
import time
import traceback
from datetime import datetime
from pathlib import Path
from typing import Dict, Final, List, Optional, Protocol, Tuple, cast

from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.webdriver import WebDriver as ChromeDriver
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import Select, WebDriverWait
from src.iching._config import (
    CLICK_DELAY,
    ICHING_URL,
    IMAGES_DIR,
    NUM_LINES,
    SCROLL_DELAY_DEFAULT,
    SCROLL_DELAY_LONG,
    SELECT_DELAY,
    SUBMIT_DELAY,
    WAIT_TIMEOUT,
)
from src.iching.core.data_models import IChingResult
from src.iching.core.result_extractor import IChingResultExtractor
from src.iching.utils.helpers import clean_images_folder

try:
    from webdriver_manager.chrome import ChromeDriverManager as _ChromeDriverManager
except ImportError:
    _ChromeDriverManager = None

HAS_WEBDRIVER_MANAGER: Final[bool] = _ChromeDriverManager is not None

_log = logging.getLogger(__name__)


class _ScriptDriver(Protocol):
    def execute_script(self, script: str, *args: object) -> object: ...


class _ScreenshotDriver(Protocol):
    def set_window_size(self, width: int, height: int, windowHandle: str = "current") -> None: ...
    def save_screenshot(self, filename: str) -> bool: ...


def _execute_script(driver: WebDriver, script: str, *args: object) -> object:
    return cast(_ScriptDriver, driver).execute_script(script, *args)


def _execute_script_int(driver: WebDriver, script: str, *args: object) -> int:
    value = _execute_script(driver, script, *args)
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str):
        return int(value.strip())
    raise TypeError(f"Script result is not convertible to int: {type(value).__name__}")


def _set_window_size(driver: WebDriver, width: int, height: int) -> None:
    cast(_ScreenshotDriver, driver).set_window_size(width, height)


def _save_screenshot(driver: WebDriver, filename: str) -> bool:
    return cast(_ScreenshotDriver, driver).save_screenshot(filename)


def _is_ready_state_complete(driver: WebDriver) -> bool:
    return str(_execute_script(driver, "return document.readyState")) == "complete"


def _create_chrome_driver() -> ChromeDriver:
    # Sử dụng webdriver-manager nếu có, nếu không thì dùng Chrome mặc định.
    if _ChromeDriverManager is not None:
        try:
            service = Service(_ChromeDriverManager().install())
            _log.info("Đã sử dụng webdriver-manager để quản lý ChromeDriver.")
            return ChromeDriver(service=service)
        except Exception as exc:
            _log.warning(f"Lỗi khi sử dụng webdriver-manager: {exc}")
            _log.info("Thử dùng Chrome mặc định...")

    return ChromeDriver()


def wait_for_page_load(driver: WebDriver, wait_timeout: int = 30) -> None:
    """
    Đợi trang web load xong hoàn toàn, bao gồm cả ảnh.

    Args:
        driver: Chrome WebDriver instance
        wait_timeout: Thời gian chờ tối đa (giây)
    """
    try:
        _log.info("Đang chờ trang web load xong...")

        # Đợi document ready state
        wait: WebDriverWait[WebDriver] = WebDriverWait(driver, wait_timeout)
        wait.until(_is_ready_state_complete)

        # Đợi thêm một chút để đảm bảo JavaScript đã chạy xong
        time.sleep(2)

        # Scroll xuống để load lazy images
        _log.info("Đang scroll để load hết ảnh...")
        last_height = _execute_script_int(driver, "return document.body.scrollHeight")
        while True:
            # Scroll xuống cuối trang
            _execute_script(driver, "window.scrollTo(0, document.body.scrollHeight);")
            time.sleep(2)

            # Tính chiều cao mới
            new_height = _execute_script_int(driver, "return document.body.scrollHeight")
            if new_height == last_height:
                break
            last_height = new_height

        # Scroll lên đầu trang
        _execute_script(driver, "window.scrollTo(0, 0);")
        time.sleep(2)

        # Đợi tất cả ảnh load xong
        # Wait for all images to be complete using polling
        max_wait = 30
        start_time = time.time()
        while time.time() - start_time < max_wait:
            all_complete = _execute_script(driver, """
                var images = document.getElementsByTagName('img');
                for (var i = 0; i < images.length; i++) {
                    if (!images[i].complete) {
                        return false;
                    }
                }
                return true;
            """)
            if all_complete:
                break
            time.sleep(0.5)
        time.sleep(3)  # Đợi thêm một chút để đảm bảo

        _log.info("Trang web đã load xong hoàn toàn!")

    except Exception as e:
        _log.warning(
            f"Không thể đợi trang load hoàn toàn: {e}, tiếp tục chụp screenshot..."
        )


def save_result_screenshot(
    driver: WebDriver, wait_timeout: int = 30
) -> Tuple[Optional[str], Optional[IChingResult]]:
    """
    Chờ trang web load xong, lưu screenshot và trích xuất thông tin.

    Args:
        driver: Chrome WebDriver instance
        wait_timeout: Thời gian chờ tối đa (giây)

    Returns:
        Tuple (screenshot_path, iching_result):
        - screenshot_path: Đường dẫn đến file ảnh đã lưu, hoặc None nếu thất bại
        - iching_result: IChingResult object nếu trích xuất thành công, None nếu thất bại
    """
    screenshot_path = None
    iching_result = None

    try:
        # Xóa các file cũ trước khi lưu ảnh mới
        clean_images_folder()

        # Tạo thư mục images nếu chưa có (sử dụng project-configured path)
        images_dir = IMAGES_DIR
        images_dir.mkdir(exist_ok=True, parents=True)

        # Đợi trang load xong
        wait_for_page_load(driver, wait_timeout)

        # Tạo tên file với timestamp
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"iching_result_{timestamp}.png"
        filepath = images_dir / filename

        # Chụp screenshot full page
        _log.info(f"Đang chụp screenshot và lưu vào: {filepath}")

        # Lấy kích thước trang
        total_width = _execute_script_int(driver, "return document.body.scrollWidth")
        total_height = _execute_script_int(driver, "return document.body.scrollHeight")

        # Set window size để chụp full page
        _set_window_size(driver, total_width, total_height)
        time.sleep(1)

        # Chụp screenshot
        _save_screenshot(driver, str(filepath))

        if filepath.exists():
            file_size = filepath.stat().st_size
            _log.info(f"Đã lưu screenshot thành công: {filepath} ({file_size} bytes)")
            screenshot_path = str(filepath)

            # Trích xuất thông tin từ ảnh
            try:
                _log.info("Bắt đầu trích xuất thông tin từ ảnh...")
                extractor = IChingResultExtractor()
                iching_result = extractor.extract_from_image(screenshot_path)

                if iching_result:
                    _log.info("Đã trích xuất thông tin thành công!")
                else:
                    _log.warning("Không thể trích xuất thông tin từ ảnh")
            except Exception as e:
                _log.error(f"Lỗi khi trích xuất thông tin: {e}")
                # Không fail toàn bộ process nếu extraction thất bại
        else:
            _log.error("Không thể tạo file screenshot")

    except Exception as e:
        _log.error(f"Lỗi khi lưu screenshot: {e}")
        traceback.print_exc()

    return screenshot_path, iching_result


def scroll_into_view(
    driver: WebDriver, element: WebElement, delay: float = SCROLL_DELAY_DEFAULT
) -> None:
    """Scroll element vào giữa màn hình."""
    try:
        _execute_script(
            driver,
            "arguments[0].scrollIntoView({behavior: 'smooth', block: 'center'});",
            element,
        )
        time.sleep(delay)
    except Exception as e:
        _log.warning(f"Không thể scroll element: {e}")


def click_with_fallback(driver: WebDriver, element: WebElement) -> None:
    """Click element, fallback sang JavaScript nếu cần."""
    try:
        element.click()
    except Exception as e:
        try:
            _execute_script(driver, "arguments[0].click();", element)
        except Exception as js_e:
            raise RuntimeError(
                f"Không thể click element: normal click failed ({e}), JavaScript click failed ({js_e})"
            ) from js_e


def ensure_checkbox_checked(
    driver: WebDriver, wait: WebDriverWait[WebDriver], checkbox_id: str
) -> None:
    """Đảm bảo checkbox được tick."""
    try:
        checkbox = wait.until(EC.presence_of_element_located((By.ID, checkbox_id)))
        if checkbox.is_selected():
            _log.info(f"Checkbox {checkbox_id} đã được tick sẵn.")
            return

        _log.info(f"Đang tick vào checkbox {checkbox_id}...")
        scroll_into_view(driver, checkbox, delay=SCROLL_DELAY_LONG)
        wait.until(EC.element_to_be_clickable((By.ID, checkbox_id)))
        click_with_fallback(driver, checkbox)
        _log.info(f"Đã tick vào checkbox {checkbox_id} thành công!")
    except Exception as exc:
        _log.warning(f"Lỗi khi click checkbox, thử dùng JavaScript: {exc}")
        try:
            _execute_script(driver, f"document.getElementById('{checkbox_id}').click();")
            _log.info(f"Đã tick vào checkbox {checkbox_id} bằng JavaScript!")
        except Exception as js_exc:
            raise RuntimeError(
                f"Không thể tick checkbox {checkbox_id}: {exc}, JavaScript fallback cũng thất bại: {js_exc}"
            ) from js_exc


def clear_all_haodong(driver: WebDriver) -> None:
    """Bỏ chọn toàn bộ checkbox HaoDong."""
    _log.info("Đang kiểm tra và bỏ chọn các checkbox HaoDong...")
    for line_num in range(1, NUM_LINES + 1):
        checkbox_id = f"HaoDong{line_num}"
        try:
            checkbox = driver.find_element(By.ID, checkbox_id)
            if checkbox.is_selected():
                scroll_into_view(driver, checkbox, delay=CLICK_DELAY)
                click_with_fallback(driver, checkbox)
                _log.info(f"  Đã bỏ chọn checkbox {checkbox_id}")
            else:
                _log.info(f"  Checkbox {checkbox_id} chưa được chọn, bỏ qua")
        except Exception as exc:
            _log.warning(f"  Không tìm thấy checkbox {checkbox_id}: {exc}")

    _log.info("Đã hoàn thành việc kiểm tra và bỏ chọn các checkbox HaoDong.")


def handle_single_line(
    driver: WebDriver,
    wait: WebDriverWait[WebDriver],
    info: Dict[str, bool],
    line_num: int,
) -> None:
    """Xử lý một vạch trong form."""
    if line_num < 1 or line_num > NUM_LINES:
        raise ValueError(
            f"line_num phải trong khoảng 1-{NUM_LINES}, nhận được: {line_num}"
        )

    select_id = f"Hao{line_num}"
    _log.info(f"Xử lý vạch {line_num}...")

    try:
        select_element = wait.until(EC.presence_of_element_located((By.ID, select_id)))
        select = Select(select_element)

        if info["is_solid"]:
            select.select_by_value("1")
            _log.info(f"  Đã chọn vạch liền (———) cho {select_id}")
        else:
            select.select_by_value("0")
            _log.info(f"  Đã chọn vạch đứt (—　—) cho {select_id}")

        time.sleep(SELECT_DELAY)

        if not info["is_red"]:
            _log.info(f"  Vạch không phải màu đỏ, không tick HaoDong{line_num}")
            return

        checkbox_id = f"HaoDong{line_num}"
        checkbox = wait.until(EC.presence_of_element_located((By.ID, checkbox_id)))
        if checkbox.is_selected():
            _log.info(f"  Checkbox {checkbox_id} đã được tick sẵn")
            return

        scroll_into_view(driver, checkbox)
        click_with_fallback(driver, checkbox)
        _log.info(f"  Đã tick checkbox {checkbox_id} (vạch màu đỏ)")
    except Exception as e:
        raise RuntimeError(f"Lỗi khi xử lý vạch {line_num}: {e}") from e


def click_submit_button(driver: WebDriver, wait: WebDriverWait[WebDriver]) -> None:
    """Click nút 'Lập quẻ'."""
    _log.info("Đang tìm và click button 'Lập quẻ'...")
    try:
        submit_button = wait.until(
            EC.element_to_be_clickable((By.NAME, "submitsearch"))
        )
        scroll_into_view(driver, submit_button, delay=SCROLL_DELAY_LONG)
        click_with_fallback(driver, submit_button)
        time.sleep(SUBMIT_DELAY)
        _log.info("Đã submit form!")
    except Exception as exc:
        _log.warning(f"Lỗi khi click button 'Lập quẻ' bằng NAME: {exc}")
        try:
            submit_button = driver.find_element(
                By.XPATH, "//button[contains(text(), 'Lập quẻ')]"
            )
            scroll_into_view(driver, submit_button, delay=SCROLL_DELAY_LONG)
            click_with_fallback(driver, submit_button)
            time.sleep(SUBMIT_DELAY)
            _log.info("Đã click button 'Lập quẻ' bằng XPath!")
        except Exception as fallback_exc:
            raise RuntimeError(
                f"Không thể tìm thấy button 'Lập quẻ': "
                f"NAME selector failed ({exc}), XPath selector failed ({fallback_exc})"
            ) from fallback_exc


def fill_web_form(
    line_info: List[Dict[str, bool]],
    auto_close: bool = False,
    stop_on_error: bool = False,
) -> None:
    """
    Mở trình duyệt, điền form và submit.

    Args:
        line_info: Danh sách 6 dict chứa thông tin vạch
        auto_close: Nếu True, tự động đóng trình duyệt sau khi submit
                   Nếu False, chờ user nhấn Enter
        stop_on_error: Nếu True, dừng xử lý và re-raise exception khi gặp lỗi
                      khi xử lý một vạch. Nếu False (mặc định), tiếp tục xử lý
                      các vạch còn lại khi gặp lỗi. Lưu ý: Khi stop_on_error=False,
                      việc tiếp tục xử lý có thể dẫn đến form submission không hoàn chỉnh
                      nếu một hoặc nhiều vạch không được điền thành công.

    Raises:
        ValueError: Nếu line_info không có đủ 6 phần tử
        RuntimeError: Nếu không thể khởi tạo driver hoặc xử lý form.
                     Khi stop_on_error=True, cũng re-raise exception từ handle_single_line
                     nếu xử lý một vạch thất bại.
    """
    if len(line_info) < NUM_LINES:
        raise ValueError(
            f"line_info phải có ít nhất {NUM_LINES} phần tử, nhận được {len(line_info)}"
        )

    _log.info(f"Đang mở trình duyệt với URL: {ICHING_URL}")

    driver: Optional[ChromeDriver] = None
    try:
        driver = _create_chrome_driver()

        driver.get(ICHING_URL)
        wait: WebDriverWait[WebDriver] = WebDriverWait(driver, WAIT_TIMEOUT)

        ensure_checkbox_checked(driver, wait, "IsTietKhi")
        clear_all_haodong(driver)

        for line_num in range(1, NUM_LINES + 1):
            line_info_item = line_info[line_num - 1]
            try:
                handle_single_line(driver, wait, line_info_item, line_num)
            except Exception as exc:
                _log.error(f"  Lỗi khi xử lý Hao{line_num}: {exc}")
                if stop_on_error:
                    # Re-raise exception để caller có thể quyết định xử lý
                    raise
                # Tiếp tục với các vạch khác thay vì dừng lại

        _log.info("Đã hoàn thành việc điền form!")
        click_submit_button(driver, wait)

        # Chờ trang load xong, lưu screenshot và trích xuất thông tin
        screenshot_path, iching_result = save_result_screenshot(
            driver, wait_timeout=WAIT_TIMEOUT
        )
        if screenshot_path:
            _log.info(f"Screenshot đã được lưu tại: {screenshot_path}")

        # Log thông tin đã trích xuất nếu có
        if iching_result:
            _log.info("=== THÔNG TIN ĐÃ TRÍCH XUẤT ===")
            _log.info(f"Nhật thần: {iching_result.nhat_than}")
            _log.info(f"Nguyệt lệnh: {iching_result.nguyet_lenh}")
            _log.info(
                f"Thế: Hào {iching_result.the_vi_tri}, Ứng: Hào {iching_result.ung_vi_tri}"
            )
            if iching_result.tk_vi_tri:
                _log.info(f"TK: Hào {', '.join(map(str, iching_result.tk_vi_tri))}")

            # Log hào động
            hao_dong_trai = [h.hao for h in iching_result.que_trai if h.is_dong]
            hao_dong_phai = [h.hao for h in iching_result.que_phai if h.is_dong]
            if hao_dong_trai:
                _log.info(f"Hào động quẻ trái: {', '.join(map(str, hao_dong_trai))}")
            if hao_dong_phai:
                _log.info(f"Hào động quẻ phải: {', '.join(map(str, hao_dong_phai))}")
            if not hao_dong_trai and not hao_dong_phai:
                _log.info("Không có hào động")

            # Log P.Thần cho các hào có giá trị
            phuc_than_info = [
                (h.hao, h.phuc_than) for h in iching_result.que_trai if h.phuc_than
            ]
            if phuc_than_info:
                _log.info(
                    "P.Thần (quẻ trái): "
                    + ", ".join([f"Hào {h}: {pt}" for h, pt in phuc_than_info])
                )

            _log.info("=== KẾT THÚC THÔNG TIN TRÍCH XUẤT ===")

            # Lưu kết quả vào file JSON (optional)
            try:
                if screenshot_path is None:
                    raise ValueError("screenshot_path is None")
                json_path = Path(screenshot_path).with_suffix(".json")
                with open(json_path, "w", encoding="utf-8") as f:
                    json.dump(iching_result.to_dict(), f, ensure_ascii=False, indent=2)
                _log.info(f"Đã lưu kết quả trích xuất vào: {json_path}")
            except Exception as e:
                _log.warning(f"Không thể lưu kết quả vào JSON: {e}")

        if not auto_close:
            _log.info("Trình duyệt sẽ giữ mở. Nhấn Enter để đóng...")
            try:
                input("")
            except (EOFError, KeyboardInterrupt):
                _log.info("Đang đóng trình duyệt...")
    finally:
        if driver is not None:
            try:
                driver.quit()
            except Exception as e:
                _log.warning(f"Lỗi khi đóng driver: {e}")
