from __future__ import annotations

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from src.utils.pdf_tools import OCR_MODES, convert_pdf_to_markdown, extract_pdf_page_range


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
        self.ocr_mode_var = tk.StringVar(value="accurate")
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

        mode_row = ttk.Frame(self)
        mode_row.grid(row=4, column=0, sticky="ew", pady=(0, 8))
        mode_row.columnconfigure(1, weight=1)
        ttk.Label(mode_row, text="Chế độ OCR").grid(row=0, column=0, sticky="w")
        ttk.Combobox(
            mode_row,
            textvariable=self.ocr_mode_var,
            values=list(OCR_MODES),
            state="readonly",
            width=12,
        ).grid(row=0, column=1, sticky="w", padx=(8, 0))

        ttk.Label(
            self,
            text="Trang scan sẽ tự OCR nếu máy đã cài Tesseract với ngôn ngữ vie và eng.",
        ).grid(row=5, column=0, sticky="w", pady=(0, 16))

        ttk.Button(self, text="Chuyển sang MD", command=self.convert_pdf).grid(row=6, column=0, sticky="e")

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

    def convert_pdf(self) -> None:
        input_pdf = self.input_pdf_var.get().strip()
        output_dir = self.output_dir_var.get().strip()
        ocr_mode = self.ocr_mode_var.get().strip() or "accurate"

        if not input_pdf:
            messagebox.showerror("Thiếu dữ liệu", "Vui lòng chọn file PDF nguồn.")
            return

        if not output_dir:
            messagebox.showerror("Thiếu dữ liệu", "Vui lòng chọn thư mục lưu file.")
            return

        try:
            output_path = convert_pdf_to_markdown(input_pdf, output_dir, ocr_mode=ocr_mode)
        except ValueError as error:
            messagebox.showerror("Lỗi dữ liệu", str(error))
            return
        except Exception as error:
            messagebox.showerror("Lỗi xử lý", f"Không thể chuyển file PDF sang Markdown.\nChi tiết: {error}")
            return

        messagebox.showinfo("Thành công", f"Đã tạo file Markdown tại:\n{output_path}")


class SmallPdfApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Small PDF")
        self.root.resizable(False, False)
        self._build_ui()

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
        notebook.add(PdfToMarkdownTab(notebook), text="PDF -> MD")


def main() -> None:
    root = tk.Tk()
    SmallPdfApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
