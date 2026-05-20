from __future__ import annotations

import sys
import threading
from functools import partial
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

# Add project root to sys.path for proper module imports
_PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from src.utils.pdf_tools_gemini import convert_pdf_to_markdown_gemini
from src.utils.epub_tools import convert_epub_to_pdf
from src.utils.pdf_tools import configure_marker_env, convert_pdf_to_markdown, extract_pdf_page_range
from src.utils.pdf_tools_aws import AwsJobCancelledError, convert_pdf_to_markdown_aws


class PdfCutterTab(ttk.Frame):
    def __init__(self, parent: ttk.Notebook) -> None:
        super().__init__(parent, padding=16)
        self.input_pdf_var = tk.StringVar()
        self.start_page_var = tk.StringVar()
        self.end_page_var = tk.StringVar()
        self.output_dir_var = tk.StringVar()
        self._build_ui()

    def _build_ui(self) -> None:
        self.columnconfigure(0, weight=1)

        ttk.Label(self, text="File PDF nguồn").grid(row=0, column=0, sticky="w", pady=(0, 6))
        input_row = ttk.Frame(self)
        input_row.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        input_row.columnconfigure(0, weight=1)
        ttk.Entry(input_row, textvariable=self.input_pdf_var, width=52).grid(row=0, column=0, sticky="ew")
        ttk.Button(input_row, text="Chọn PDF", command=self.choose_input_pdf).grid(row=0, column=1, padx=(8, 0))

        pages_row = ttk.Frame(self)
        pages_row.grid(row=2, column=0, sticky="ew", pady=(0, 12))
        ttk.Label(pages_row, text="Số trang đầu tiên cắt").grid(row=0, column=0, sticky="w")
        ttk.Entry(pages_row, textvariable=self.start_page_var, width=12).grid(row=1, column=0, sticky="w", pady=(6, 0))
        ttk.Label(pages_row, text="Số trang cuối cùng cắt").grid(row=0, column=1, sticky="w", padx=(16, 0))
        ttk.Entry(pages_row, textvariable=self.end_page_var, width=12).grid(row=1, column=1, sticky="w", padx=(16, 0), pady=(6, 0))

        ttk.Label(self, text="Địa chỉ lưu file sau khi cắt").grid(row=3, column=0, sticky="w", pady=(0, 6))
        output_row = ttk.Frame(self)
        output_row.grid(row=4, column=0, sticky="ew", pady=(0, 16))
        output_row.columnconfigure(0, weight=1)
        ttk.Entry(output_row, textvariable=self.output_dir_var, width=52).grid(row=0, column=0, sticky="ew")
        ttk.Button(output_row, text="Chọn thư mục", command=self.choose_output_dir).grid(row=0, column=1, padx=(8, 0))

        ttk.Button(self, text="Cắt PDF", command=self.cut_pdf).grid(row=5, column=0, sticky="e")

    def choose_input_pdf(self) -> None:
        selected_file = filedialog.askopenfilename(
            title="Chọn file PDF",
            filetypes=[("PDF files", "*.pdf")],
        )
        if selected_file:
            self.input_pdf_var.set(selected_file)

    def choose_output_dir(self) -> None:
        selected_dir = filedialog.askdirectory(title="Chọn thư mục lưu file")
        if selected_dir:
            self.output_dir_var.set(selected_dir)

    def cut_pdf(self) -> None:
        input_pdf = self.input_pdf_var.get().strip()
        start_page_raw = self.start_page_var.get().strip()
        end_page_raw = self.end_page_var.get().strip()
        output_dir = self.output_dir_var.get().strip()

        if not input_pdf:
            messagebox.showerror("Thiếu dữ liệu", "Vui lòng chọn file PDF nguồn.")
            return

        if not output_dir:
            messagebox.showerror("Thiếu dữ liệu", "Vui lòng chọn thư mục lưu file.")
            return

        if not start_page_raw:
            messagebox.showerror("Thiếu dữ liệu", "Vui lòng nhập số trang đầu tiên cần cắt.")
            return

        if not end_page_raw:
            messagebox.showerror("Thiếu dữ liệu", "Vui lòng nhập số trang cuối cùng cần cắt.")
            return

        try:
            start_page = self._parse_page_number(start_page_raw, "Số trang đầu tiên")
            end_page = self._parse_page_number(end_page_raw, "Số trang cuối cùng")
            output_path = extract_pdf_page_range(input_pdf, start_page, end_page, output_dir)
        except ValueError as error:
            messagebox.showerror("Lỗi dữ liệu", str(error))
            return
        except Exception as error:
            messagebox.showerror("Lỗi xử lý", f"Không thể cắt file PDF.\nChi tiết: {error}")
            return

        messagebox.showinfo("Thành công", f"Đã tạo file PDF mới tại:\n{output_path}")

    @staticmethod
    def _parse_page_number(value: str, label: str) -> int:
        try:
            page_number = int(value)
        except ValueError as error:
            raise ValueError(f"{label} phải là số nguyên dương.") from error

        if page_number <= 0:
            raise ValueError(f"{label} phải lớn hơn 0.")

        return page_number


class PdfToMarkdownTab(ttk.Frame):
    def __init__(self, parent: ttk.Notebook) -> None:
        super().__init__(parent, padding=16)
        self.input_pdf_var = tk.StringVar()
        self.output_dir_var = tk.StringVar()
        self.progress_text_var = tk.StringVar(value="")
        self.progress_value_var = tk.DoubleVar(value=0.0)
        self.progress_bar: ttk.Progressbar | None = None
        self.convert_local_button: ttk.Button | None = None
        self.convert_aws_button: ttk.Button | None = None
        self.convert_unstructured_button: ttk.Button | None = None
        self.convert_gemini_button: ttk.Button | None = None
        self._aws_cancel_event: threading.Event | None = None
        self._aws_job_running = False
        self._build_ui()

    def _build_ui(self) -> None:
        self.columnconfigure(0, weight=1)

        ttk.Label(self, text="File PDF nguồn").grid(row=0, column=0, sticky="w", pady=(0, 6))
        input_row = ttk.Frame(self)
        input_row.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        input_row.columnconfigure(0, weight=1)
        ttk.Entry(input_row, textvariable=self.input_pdf_var, width=52).grid(row=0, column=0, sticky="ew")
        ttk.Button(input_row, text="Chọn PDF", command=self.choose_input_pdf).grid(row=0, column=1, padx=(8, 0))

        ttk.Label(self, text="Địa chỉ lưu file Markdown").grid(row=2, column=0, sticky="w", pady=(0, 6))
        output_row = ttk.Frame(self)
        output_row.grid(row=3, column=0, sticky="ew", pady=(0, 12))
        output_row.columnconfigure(0, weight=1)
        ttk.Entry(output_row, textvariable=self.output_dir_var, width=52).grid(row=0, column=0, sticky="ew")
        ttk.Button(output_row, text="Chọn thư mục", command=self.choose_output_dir).grid(row=0, column=1, padx=(8, 0))

        ttk.Label(
            self,
            text="Local: marker GPU. AWS: SageMaker. Unstructured: CPU. Gemini: Vision API (scan PDF).",
        ).grid(row=4, column=0, sticky="w", pady=(0, 16))

        self.progress_bar = ttk.Progressbar(
            self,
            orient="horizontal",
            mode="determinate",
            variable=self.progress_value_var,
            maximum=100,
        )
        self.progress_bar.grid(row=5, column=0, sticky="ew", pady=(0, 6))
        ttk.Label(self, textvariable=self.progress_text_var).grid(row=6, column=0, sticky="w", pady=(0, 10))

        button_row = ttk.Frame(self)
        button_row.grid(row=7, column=0, sticky="e")
        self.convert_local_button = ttk.Button(button_row, text="Chuyển sang MD (Local)", command=self.convert_pdf_local)
        self.convert_local_button.grid(row=0, column=0)
        self.convert_aws_button = ttk.Button(button_row, text="Chuyển sang MD (AWS)", command=self.convert_pdf_aws)
        self.convert_aws_button.grid(row=0, column=1, padx=(8, 0))
        self.convert_unstructured_button = ttk.Button(
            button_row,
            text="Chuyển sang MD (Unstructured)",
            command=self.convert_pdf_unstructured,
        )
        self.convert_unstructured_button.grid(row=0, column=2, padx=(8, 0))
        self.convert_gemini_button = ttk.Button(
            button_row,
            text="Chuyển sang MD (Gemini)",
            command=self.convert_pdf_gemini,
        )
        self.convert_gemini_button.grid(row=0, column=3, padx=(8, 0))

    def choose_input_pdf(self) -> None:
        selected_file = filedialog.askopenfilename(
            title="Chọn file PDF",
            filetypes=[("PDF files", "*.pdf")],
        )
        if selected_file:
            self.input_pdf_var.set(selected_file)

    def choose_output_dir(self) -> None:
        selected_dir = filedialog.askdirectory(title="Chọn thư mục lưu file")
        if selected_dir:
            self.output_dir_var.set(selected_dir)

    def _set_convert_busy(self, busy: bool) -> None:
        state = "disabled" if busy else "normal"
        if self.convert_local_button is not None:
            self.convert_local_button.configure(state=state)
        if self.convert_aws_button is not None:
            self.convert_aws_button.configure(state=state)
        if self.convert_unstructured_button is not None:
            self.convert_unstructured_button.configure(state=state)
        if self.convert_gemini_button is not None:
            self.convert_gemini_button.configure(state=state)

    def _start_indeterminate(self, message: str) -> None:
        if self.progress_bar is not None:
            self.progress_bar.configure(mode="indeterminate")
            self.progress_bar.start(10)
        self.progress_value_var.set(0.0)
        self.progress_text_var.set(message)

    def _stop_progress(self) -> None:
        if self.progress_bar is not None:
            self.progress_bar.stop()
            self.progress_bar.configure(mode="determinate")

    def _on_local_progress(self, processed: int, total: int) -> None:
        if processed == 0:
            self._start_indeterminate("Đang xử lý...")
            return

        self._stop_progress()
        self.progress_value_var.set(100.0)
        self.progress_text_var.set("Hoàn tất chuyển đổi.")

    def _on_aws_status(self, message: str) -> None:
        self._start_indeterminate(message)

    def _on_gemini_progress(self, processed: int, total: int) -> None:
        if processed == 0:
            self._stop_progress()
            if self.progress_bar is not None:
                self.progress_bar.configure(mode="determinate")
            self.progress_value_var.set(0.0)
            self.progress_text_var.set(f"Đang xử lý trang 0/{total}...")
            return

        pct = (processed / total) * 100
        self.progress_value_var.set(pct)
        self.progress_text_var.set(f"Đang xử lý trang {processed}/{total}...")

        if processed == total:
            self.progress_text_var.set("Hoàn tất chuyển đổi (Gemini).")

    def _validate_inputs(self) -> tuple[str, str] | None:
        input_pdf = self.input_pdf_var.get().strip()
        output_dir = self.output_dir_var.get().strip()

        if not input_pdf:
            messagebox.showerror("Thiếu dữ liệu", "Vui lòng chọn file PDF nguồn.")
            return None

        if not output_dir:
            messagebox.showerror("Thiếu dữ liệu", "Vui lòng chọn thư mục lưu file.")
            return None

        return input_pdf, output_dir

    def _dispatch_local_progress(self, processed: int, total: int) -> None:
        self.after(0, lambda: self._on_local_progress(processed, total))

    def _dispatch_aws_status(self, message: str) -> None:
        self.after(0, lambda: self._on_aws_status(message))

    def _dispatch_gemini_progress(self, processed: int, total: int) -> None:
        self.after(0, lambda: self._on_gemini_progress(processed, total))

    def convert_pdf_local(self) -> None:
        validated = self._validate_inputs()
        if validated is None:
            return

        input_pdf, output_dir = validated
        self.progress_value_var.set(0.0)
        self.progress_text_var.set("")
        self._set_convert_busy(True)
        self._on_local_progress(0, 1)

        def _run() -> None:
            try:
                output_path = convert_pdf_to_markdown(
                    input_pdf,
                    output_dir,
                    progress_callback=self._dispatch_local_progress,
                )
                self.after(0, partial(_on_done, output_path))
            except Exception as error:
                self.after(0, partial(_on_error, error))

        def _on_done(output_path: str) -> None:
            self._set_convert_busy(False)
            messagebox.showinfo("Thành công", f"Đã tạo file Markdown tại:\n{output_path}")

        def _on_error(error: Exception) -> None:
            self._set_convert_busy(False)
            self._stop_progress()
            self.progress_value_var.set(0.0)
            self.progress_text_var.set("")
            messagebox.showerror("Lỗi xử lý", f"Không thể chuyển file PDF sang Markdown.\nChi tiết: {error}")

        threading.Thread(target=_run, daemon=True).start()

    def convert_pdf_unstructured(self) -> None:
        validated = self._validate_inputs()
        if validated is None:
            return

        input_pdf, output_dir = validated
        self.progress_value_var.set(0.0)
        self.progress_text_var.set("")
        self._set_convert_busy(True)
        self._on_local_progress(0, 1)

        def _run() -> None:
            try:
                from src.utils.pdf_tools_unstructured import (  # noqa: PLC0415
                    convert_pdf_to_markdown as convert_pdf_to_markdown_unstructured,
                )

                output_path = convert_pdf_to_markdown_unstructured(
                    input_pdf,
                    output_dir,
                    progress_callback=self._dispatch_local_progress,
                )
                self.after(0, partial(_on_done, output_path))
            except Exception as error:
                self.after(0, partial(_on_error, error))

        def _on_done(output_path: str) -> None:
            self._set_convert_busy(False)
            messagebox.showinfo("Thành công", f"Đã tạo file Markdown tại:\n{output_path}")

        def _on_error(error: Exception) -> None:
            self._set_convert_busy(False)
            self._stop_progress()
            self.progress_value_var.set(0.0)
            self.progress_text_var.set("")
            messagebox.showerror("Lỗi xử lý", f"Không thể chuyển file PDF sang Markdown (Unstructured).\nChi tiết: {error}")

        threading.Thread(target=_run, daemon=True).start()

    def convert_pdf_aws(self) -> None:
        validated = self._validate_inputs()
        if validated is None:
            return

        input_pdf, output_dir = validated
        self.progress_value_var.set(0.0)
        self.progress_text_var.set("")
        self._set_convert_busy(True)

        self._aws_cancel_event = threading.Event()
        self._aws_job_running = True
        self._on_aws_status("Đang tải file lên S3...")

        def _run() -> None:
            try:
                output_path = convert_pdf_to_markdown_aws(
                    input_pdf,
                    output_dir,
                    progress_callback=self._dispatch_aws_status,
                    cancel_event=self._aws_cancel_event,
                )
                self.after(0, partial(_on_done, output_path))
            except Exception as error:
                self.after(0, partial(_on_error, error))

        def _clear_aws_state() -> None:
            self._aws_job_running = False
            self._aws_cancel_event = None

        def _on_done(output_path: str) -> None:
            _clear_aws_state()
            self._set_convert_busy(False)
            self._stop_progress()
            self.progress_value_var.set(100.0)
            self.progress_text_var.set("Hoàn tất chuyển đổi (AWS).")
            messagebox.showinfo("Thành công", f"Đã tạo file Markdown tại:\n{output_path}")

        def _on_error(error: Exception) -> None:
            _clear_aws_state()
            self._set_convert_busy(False)
            self._stop_progress()
            self.progress_value_var.set(0.0)
            self.progress_text_var.set("")

            if isinstance(error, AwsJobCancelledError):
                messagebox.showinfo("Đã hủy", "Đã hủy job AWS.")
                return

            if isinstance(error, TimeoutError):
                messagebox.showerror("Timeout", str(error))
                return

            messagebox.showerror("Lỗi xử lý", f"Không thể chuyển file PDF sang Markdown (AWS).\nChi tiết: {error}")

        threading.Thread(target=_run, daemon=True).start()

    def convert_pdf_gemini(self) -> None:
        validated = self._validate_inputs()
        if validated is None:
            return

        input_pdf, output_dir = validated
        self.progress_value_var.set(0.0)
        self.progress_text_var.set("")
        self._set_convert_busy(True)

        def _run() -> None:
            try:
                output_path = convert_pdf_to_markdown_gemini(
                    input_pdf,
                    output_dir,
                    progress_callback=self._dispatch_gemini_progress,
                )
                self.after(0, partial(_on_done, output_path))
            except Exception as error:
                self.after(0, partial(_on_error, error))

        def _on_done(output_path: str) -> None:
            self._set_convert_busy(False)
            messagebox.showinfo("Thành công", f"Đã tạo file Markdown tại:\n{output_path}")

        def _on_error(error: Exception) -> None:
            self._set_convert_busy(False)
            self._stop_progress()
            self.progress_value_var.set(0.0)
            self.progress_text_var.set("")
            messagebox.showerror(
                "Lỗi xử lý",
                f"Không thể chuyển file PDF sang Markdown (Gemini).\nChi tiết: {error}",
            )

        threading.Thread(target=_run, daemon=True).start()

    def is_aws_job_running(self) -> bool:
        return self._aws_job_running

    def request_cancel_aws_job(self) -> None:
        if self._aws_cancel_event is not None:
            self._aws_cancel_event.set()


class EpubToPdfTab(ttk.Frame):
    def __init__(self, parent: ttk.Notebook) -> None:
        super().__init__(parent, padding=16)
        self.input_epub_var = tk.StringVar()
        self.output_dir_var = tk.StringVar()
        self.progress_text_var = tk.StringVar(value="")
        self.progress_value_var = tk.DoubleVar(value=0.0)
        self.progress_bar: ttk.Progressbar | None = None
        self.convert_button: ttk.Button | None = None
        self._build_ui()

    def _build_ui(self) -> None:
        self.columnconfigure(0, weight=1)

        ttk.Label(self, text="File EPUB nguon").grid(row=0, column=0, sticky="w", pady=(0, 6))
        input_row = ttk.Frame(self)
        input_row.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        input_row.columnconfigure(0, weight=1)
        ttk.Entry(input_row, textvariable=self.input_epub_var, width=52).grid(row=0, column=0, sticky="ew")
        ttk.Button(input_row, text="Chon EPUB", command=self.choose_input_epub).grid(row=0, column=1, padx=(8, 0))

        ttk.Label(self, text="Thu muc luu file PDF").grid(row=2, column=0, sticky="w", pady=(0, 6))
        output_row = ttk.Frame(self)
        output_row.grid(row=3, column=0, sticky="ew", pady=(0, 12))
        output_row.columnconfigure(0, weight=1)
        ttk.Entry(output_row, textvariable=self.output_dir_var, width=52).grid(row=0, column=0, sticky="ew")
        ttk.Button(output_row, text="Chon thu muc", command=self.choose_output_dir).grid(row=0, column=1, padx=(8, 0))

        ttk.Label(
            self,
            text="EPUB: doc spine trong sach, inline anh/CSS, xuat PDF bang Playwright Chromium.",
        ).grid(row=4, column=0, sticky="w", pady=(0, 16))

        self.progress_bar = ttk.Progressbar(
            self,
            orient="horizontal",
            mode="determinate",
            variable=self.progress_value_var,
            maximum=100,
        )
        self.progress_bar.grid(row=5, column=0, sticky="ew", pady=(0, 6))
        ttk.Label(self, textvariable=self.progress_text_var).grid(row=6, column=0, sticky="w", pady=(0, 10))

        self.convert_button = ttk.Button(self, text="Chuyen sang PDF", command=self.convert_epub)
        self.convert_button.grid(row=7, column=0, sticky="e")

    def choose_input_epub(self) -> None:
        selected_file = filedialog.askopenfilename(
            title="Chon file EPUB",
            filetypes=[("EPUB files", "*.epub")],
        )
        if selected_file:
            self.input_epub_var.set(selected_file)

    def choose_output_dir(self) -> None:
        selected_dir = filedialog.askdirectory(title="Chon thu muc luu file")
        if selected_dir:
            self.output_dir_var.set(selected_dir)

    def _validate_inputs(self) -> tuple[str, str] | None:
        input_epub = self.input_epub_var.get().strip()
        output_dir = self.output_dir_var.get().strip()

        if not input_epub:
            messagebox.showerror("Thieu du lieu", "Vui long chon file EPUB nguon.")
            return None

        if not output_dir:
            messagebox.showerror("Thieu du lieu", "Vui long chon thu muc luu file.")
            return None

        return input_epub, output_dir

    def _set_busy(self, busy: bool) -> None:
        if self.convert_button is not None:
            self.convert_button.configure(state="disabled" if busy else "normal")

    def _on_progress(self, processed: int, total: int) -> None:
        if total <= 0:
            self.progress_value_var.set(0.0)
            self.progress_text_var.set("Dang doc EPUB...")
            return

        pct = (processed / total) * 100
        self.progress_value_var.set(pct)
        self.progress_text_var.set(f"Dang xu ly chapter {processed}/{total}...")

        if processed == total:
            self.progress_text_var.set("Dang xuat PDF...")

    def _dispatch_progress(self, processed: int, total: int) -> None:
        self.after(0, lambda: self._on_progress(processed, total))

    def convert_epub(self) -> None:
        validated = self._validate_inputs()
        if validated is None:
            return

        input_epub, output_dir = validated
        self.progress_value_var.set(0.0)
        self.progress_text_var.set("")
        self._set_busy(True)

        def _run() -> None:
            try:
                output_path = convert_epub_to_pdf(
                    input_epub,
                    output_dir,
                    progress_callback=self._dispatch_progress,
                )
                self.after(0, partial(_on_done, output_path))
            except Exception as error:
                self.after(0, partial(_on_error, error))

        def _on_done(output_path: str) -> None:
            self._set_busy(False)
            self.progress_value_var.set(100.0)
            self.progress_text_var.set("Hoan tat chuyen doi.")
            messagebox.showinfo("Thanh cong", f"Da tao file PDF tai:\n{output_path}")

        def _on_error(error: Exception) -> None:
            self._set_busy(False)
            self.progress_value_var.set(0.0)
            self.progress_text_var.set("")
            messagebox.showerror("Loi xu ly", f"Khong the chuyen file EPUB sang PDF.\nChi tiet: {error}")

        threading.Thread(target=_run, daemon=True).start()


class SmallPdfApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Small PDF")
        self.root.resizable(False, False)
        self.pdf_to_markdown_tab: PdfToMarkdownTab | None = None
        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self) -> None:
        container = ttk.Frame(self.root, padding=12)
        container.grid(row=0, column=0, sticky="nsew")
        container.columnconfigure(0, weight=1)
        container.rowconfigure(0, weight=1)

        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)

        notebook = ttk.Notebook(container)
        notebook.grid(row=0, column=0, sticky="nsew")

        notebook.add(PdfCutterTab(notebook), text="Cắt PDF")

        self.pdf_to_markdown_tab = PdfToMarkdownTab(notebook)
        notebook.add(self.pdf_to_markdown_tab, text="PDF -> MD")

        notebook.add(EpubToPdfTab(notebook), text="EPUB -> PDF")

    def _on_close(self) -> None:
        if self.pdf_to_markdown_tab is None or not self.pdf_to_markdown_tab.is_aws_job_running():
            self.root.destroy()
            return

        should_cancel = messagebox.askyesno(
            "Job AWS đang chạy",
            "Đang có job AWS đang chạy. Bạn có muốn hủy job trước khi thoát không?",
        )
        if not should_cancel:
            return

        self.pdf_to_markdown_tab.request_cancel_aws_job()
        self._wait_for_aws_cancel_then_close()

    def _wait_for_aws_cancel_then_close(self) -> None:
        if self.pdf_to_markdown_tab is not None and self.pdf_to_markdown_tab.is_aws_job_running():
            self.root.after(300, self._wait_for_aws_cancel_then_close)
            return
        self.root.destroy()


def main() -> None:
    from dotenv import load_dotenv  # noqa: PLC0415
    import logging  # noqa: PLC0415
    
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    configure_marker_env()
    root = tk.Tk()
    SmallPdfApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
