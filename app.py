from flask import Flask, render_template, request, jsonify, send_file
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
import re
import tempfile
import urllib.parse
from io import BytesIO

import pandas as pd
import requests
from openpyxl import load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from main import analyze_file

app = Flask(__name__)


def clean_audio_url(value):
    if pd.isna(value):
        return ""

    text = str(value).strip()
    if not text:
        return ""

    url_match = re.search(r"https?://[^\s\"'<>]+", text)
    if url_match:
        text = url_match.group(0)
    elif text.lower().startswith("www."):
        text = f"https://{text}"

    text = text.strip().strip("\"'<>")
    parsed = urllib.parse.urlsplit(text)
    if parsed.scheme in ("http", "https"):
        path = urllib.parse.quote(parsed.path, safe="/%")
        query = urllib.parse.quote_plus(parsed.query, safe="=&%:/?+,")
        text = urllib.parse.urlunsplit(
            (parsed.scheme, parsed.netloc, path, query, parsed.fragment)
        )

    return text


def create_download_session():
    retry = Retry(
        total=3,
        connect=3,
        read=3,
        status=3,
        backoff_factor=1,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET",),
    )
    adapter = HTTPAdapter(max_retries=retry)
    session = requests.Session()
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session


def download_audio(url):
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("URL must start with http:// or https://")

    file_ext = os.path.splitext(parsed.path)[1] or ".audio"
    fd, temp_path = tempfile.mkstemp(suffix=file_ext)
    os.close(fd)

    try:
        session = create_download_session()
        response = session.get(
            url,
            stream=True,
            timeout=DOWNLOAD_TIMEOUT,
            headers=REQUEST_HEADERS,
            allow_redirects=True,
        )
        response.raise_for_status()

        with open(temp_path, "wb") as fh:
            for chunk in response.iter_content(chunk_size=8192):
                if chunk:
                    fh.write(chunk)

        if os.path.getsize(temp_path) == 0:
            raise ValueError("Downloaded file is empty.")
    except Exception:
        if os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                pass
        raise

    return temp_path


RESULT_COLUMNS = [
    "s_no",
    "audio_url",
    "status",
    "duration_seconds",
    "silence_duration_seconds",
    "silence_fraction",
    "mean_rms",
    "mean_rms_duration_seconds",
    "mean_rms_db",
    "mean_rms_db_duration_seconds",
    "spectral_flatness",
    "spectral_flatness_duration_seconds",
    "active_audio_duration_seconds",
    "activity_fraction",
    "score",
    "label",
    "error_message",
]

MAX_WORKERS = int(os.environ.get("AUDIO_ANALYSIS_WORKERS", "8"))
DOWNLOAD_TIMEOUT = (10, 90)
AUDIO_URL_HEADERS = (
    "audiourl",
    "recordingurl",
    "recordinglink",
    "audiolink",
    "url",
)
REQUEST_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/125.0 Safari/537.36"
    ),
    "Accept": "audio/*,*/*;q=0.8",
}

EXCEL_HEADERS = {
    "s_no": "Analysis S.No",
    "audio_url": "Analyzed URL",
    "status": "Quality Status",
    "duration_seconds": "Duration (Seconds)",
    "silence_duration_seconds": "Silence Duration (Seconds)",
    "silence_fraction": "Silence Fraction",
    "mean_rms": "Mean RMS",
    "mean_rms_duration_seconds": "Mean RMS Calculated Over (Seconds)",
    "mean_rms_db": "Mean RMS (dB)",
    "mean_rms_db_duration_seconds": "Mean RMS (dB) Calculated Over (Seconds)",
    "spectral_flatness": "Spectral Flatness",
    "spectral_flatness_duration_seconds": "Spectral Flatness Calculated Over (Seconds)",
    "active_audio_duration_seconds": "Active Audio Duration (Seconds)",
    "activity_fraction": "Activity Fraction",
    "score": "Score",
    "label": "Audio Quality Label",
    "error_message": "Error / Remarks",
}


def analyze_audio_url(url):
    temp_path = None
    try:
        temp_path = download_audio(url)
        return analyze_file(temp_path)
    finally:
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                pass


def result_row_for_url(index, url):
    row = {column: None for column in RESULT_COLUMNS}
    cleaned_url = clean_audio_url(url)
    row["s_no"] = index + 1
    row["audio_url"] = cleaned_url or url

    if not cleaned_url:
        row["status"] = "error"
        row["label"] = "error"
        row["error_message"] = "Audio URL is empty."
        return row

    try:
        result = analyze_audio_url(cleaned_url)
        for column in RESULT_COLUMNS:
            if column not in ("s_no", "audio_url", "status", "error_message"):
                row[column] = result.get(column)
        duration = float(result.get("duration_seconds") or 0.0)
        silence_fraction = float(result.get("silence_fraction") or 0.0)
        activity_fraction = float(result.get("activity_fraction") or 0.0)
        row["silence_duration_seconds"] = duration * silence_fraction
        row["active_audio_duration_seconds"] = duration * activity_fraction
        row["mean_rms_duration_seconds"] = duration
        row["mean_rms_db_duration_seconds"] = duration
        row["spectral_flatness_duration_seconds"] = duration
        row["status"] = "success"
        row["error_message"] = ""
    except Exception as exc:
        row["status"] = "error"
        row["label"] = "error"
        row["error_message"] = str(exc)

    return row


def analyze_urls_bulk(urls):
    rows = [None] * len(urls)
    worker_count = min(MAX_WORKERS, max(1, len(urls)))

    with ThreadPoolExecutor(max_workers=worker_count) as executor:
        futures = {
            executor.submit(result_row_for_url, index, url): index
            for index, url in enumerate(urls)
        }
        for future in as_completed(futures):
            index = futures[future]
            rows[index] = future.result()

    return rows


def safe_sheet_name(name, used_names):
    cleaned = re.sub(r"[\[\]\*\?/\\:]", "_", str(name or "Sheet")).strip() or "Sheet"
    cleaned = cleaned[:31]
    candidate = cleaned
    suffix = 1
    while candidate in used_names:
        suffix_text = f"_{suffix}"
        candidate = f"{cleaned[:31 - len(suffix_text)]}{suffix_text}"
        suffix += 1
    used_names.add(candidate)
    return candidate


def build_analyzed_dataframe(df, urls):
    original_df = df.drop(columns=["__audio_url_to_analyze"]).reset_index(drop=True)
    rows = analyze_urls_bulk(urls)
    analysis_df = pd.DataFrame(rows, columns=RESULT_COLUMNS).rename(columns=EXCEL_HEADERS)
    return pd.concat([original_df, analysis_df], axis=1)


def format_results_workbook(output_path):
    workbook = load_workbook(output_path)

    header_fill = PatternFill("solid", fgColor="1F4E78")
    header_font = Font(color="FFFFFF", bold=True)
    success_fill = PatternFill("solid", fgColor="E2F0D9")
    error_fill = PatternFill("solid", fgColor="FCE4D6")

    if "Summary" in workbook.sheetnames:
        del workbook["Summary"]

    total_count = 0
    success_count = 0
    error_count = 0
    all_audio_statuses = None

    for worksheet in workbook.worksheets:
        headers = {
            str(worksheet.cell(row=1, column=column).value): column
            for column in range(1, worksheet.max_column + 1)
        }
        status_column = headers.get("Quality Status")

        worksheet.freeze_panes = "A2"
        worksheet.auto_filter.ref = worksheet.dimensions

        for cell in worksheet[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

        for row in worksheet.iter_rows(min_row=2):
            status = (
                str(worksheet.cell(row=row[0].row, column=status_column).value or "").lower()
                if status_column
                else ""
            )
            fill = success_fill if status == "success" else error_fill if status == "error" else None
            for cell in row:
                cell.alignment = Alignment(vertical="top", wrap_text=True)
                if fill:
                    cell.fill = fill

        for column in range(1, worksheet.max_column + 1):
            letter = worksheet.cell(row=1, column=column).column_letter
            header = str(worksheet.cell(row=1, column=column).value or "")
            if header in ("Analyzed URL", "Error / Remarks"):
                width = 55 if header == "Analyzed URL" else 45
            elif header in (
                "Duration (Seconds)",
                "Silence Duration (Seconds)",
                "Silence Fraction",
                "Mean RMS",
                "Mean RMS Calculated Over (Seconds)",
                "Mean RMS (dB)",
                "Mean RMS (dB) Calculated Over (Seconds)",
                "Spectral Flatness",
                "Spectral Flatness Calculated Over (Seconds)",
                "Active Audio Duration (Seconds)",
                "Activity Fraction",
            ):
                width = 18
            else:
                width = max(12, min(32, len(header) + 4))
            worksheet.column_dimensions[letter].width = width

        numeric_headers = {
            "Duration (Seconds)",
            "Silence Duration (Seconds)",
            "Silence Fraction",
            "Mean RMS",
            "Mean RMS Calculated Over (Seconds)",
            "Mean RMS (dB)",
            "Mean RMS (dB) Calculated Over (Seconds)",
            "Spectral Flatness",
            "Spectral Flatness Calculated Over (Seconds)",
            "Active Audio Duration (Seconds)",
            "Activity Fraction",
        }
        for header in numeric_headers:
            column = headers.get(header)
            if not column:
                continue
            for row in range(2, worksheet.max_row + 1):
                cell = worksheet.cell(row=row, column=column)
                if isinstance(cell.value, float):
                    cell.number_format = "0.0000"

        statuses = [
            str(worksheet.cell(row=row_index, column=status_column).value or "").lower()
            for row_index in range(2, worksheet.max_row + 1)
        ] if status_column else []
        if worksheet.title == "All Audio Analysis":
            all_audio_statuses = statuses
        elif all_audio_statuses is None:
            total_count += len(statuses)
            success_count += statuses.count("success")
            error_count += statuses.count("error")

    if all_audio_statuses is not None:
        total_count = len(all_audio_statuses)
        success_count = all_audio_statuses.count("success")
        error_count = all_audio_statuses.count("error")

    summary = workbook.create_sheet("Summary", 0)
    summary_data = [
        ("Audio Quality Bulk Analysis", ""),
        ("Total Audio Rows", total_count),
        ("Successfully Analyzed", success_count),
        ("Errors", error_count),
        ("Result File", "See All Audio Analysis and original sheet tabs"),
    ]
    for row_index, (label, value) in enumerate(summary_data, start=1):
        summary.cell(row=row_index, column=1, value=label)
        summary.cell(row=row_index, column=2, value=value)

    summary["A1"].font = Font(bold=True, size=14, color="1F4E78")
    summary["A1"].alignment = Alignment(horizontal="left")
    for cell in summary[2] + summary[3] + summary[4] + summary[5]:
        cell.alignment = Alignment(vertical="top")
    summary.column_dimensions["A"].width = 28
    summary.column_dimensions["B"].width = 36

    workbook.save(output_path)


def normalize_excel_header(value):
    return re.sub(r"[^a-z0-9]", "", str(value).strip().lower())


def find_audio_url_column(df):
    for column in df.columns:
        if normalize_excel_header(column) in AUDIO_URL_HEADERS:
            return column
    return None


def unique_headers(headers):
    seen = {}
    cleaned_headers = []
    for index, header in enumerate(headers, start=1):
        header_text = str(header).strip() if header not in (None, "") else f"Column {index}"
        count = seen.get(header_text, 0)
        seen[header_text] = count + 1
        cleaned_headers.append(header_text if count == 0 else f"{header_text}_{count + 1}")
    return cleaned_headers


def cell_audio_url(cell):
    if cell.hyperlink and cell.hyperlink.target:
        return clean_audio_url(cell.hyperlink.target)
    return clean_audio_url(cell.value)


def row_has_content(cells):
    return any(cell.value not in (None, "") or cell.hyperlink for cell in cells)


def find_header_row(worksheet):
    first_content_row = None
    for row in worksheet.iter_rows():
        if not row_has_content(row):
            continue

        if first_content_row is None:
            first_content_row = row[0].row

        normalized_cells = [normalize_excel_header(cell.value) for cell in row]
        if any(cell in AUDIO_URL_HEADERS for cell in normalized_cells):
            return row[0].row, True

    return first_content_row, False


def read_sheet_with_audio_links(worksheet):
    header_row, has_header = find_header_row(worksheet)
    if header_row is None:
        return pd.DataFrame()

    header_cells = list(worksheet[header_row])
    if has_header:
        headers = unique_headers([cell.value for cell in header_cells])
        first_data_row = header_row + 1
    else:
        headers = [f"Column {index}" for index in range(1, len(header_cells) + 1)]
        first_data_row = header_row

    audio_column_indexes = [
        index
        for index, header in enumerate(headers, start=1)
        if normalize_excel_header(header) in AUDIO_URL_HEADERS
    ]

    rows = []
    for row_number in range(first_data_row, worksheet.max_row + 1):
        cells = [
            worksheet.cell(row=row_number, column=column_number)
            for column_number in range(1, len(headers) + 1)
        ]
        if not row_has_content(cells):
            continue

        values = {headers[index]: cell.value for index, cell in enumerate(cells)}
        audio_url = ""

        for column_index in audio_column_indexes:
            audio_url = cell_audio_url(worksheet.cell(row=row_number, column=column_index))
            if audio_url:
                break

        if not audio_url:
            for cell in cells:
                audio_url = cell_audio_url(cell)
                if audio_url:
                    break

        values["__audio_url_to_analyze"] = audio_url
        rows.append(values)

    return pd.DataFrame(rows)


def read_excel_sheets_with_audio_links(file):
    file_bytes = file.read()
    workbook = load_workbook(BytesIO(file_bytes), data_only=False)
    sheets = []

    for worksheet in workbook.worksheets:
        df = read_sheet_with_audio_links(worksheet)
        if not df.empty:
            sheets.append((worksheet.title, df))

    if not sheets:
        raise ValueError("No rows or audio links were found in the Excel file.")

    return sheets


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/analyze-url", methods=["POST"])
def analyze_url():
    data = request.get_json(silent=True) or {}
    url = data.get("url", "").strip()
    if not url:
        return jsonify({"error": "Audio URL is required."}), 400

    try:
        result = analyze_audio_url(url)
        return jsonify(result)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route("/analyze-excel", methods=["POST"])
def analyze_excel():
    file = request.files.get("file")
    if not file or not file.filename:
        return jsonify({"error": "Excel file is required."}), 400

    try:
        sheets = read_excel_sheets_with_audio_links(file)
    except Exception as exc:
        return jsonify({"error": f"Failed to read Excel file: {exc}"}), 400

    output_path = tempfile.mktemp(suffix=".xlsx")
    used_sheet_names = set()
    combined_results = []
    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        for sheet_name, df in sheets:
            urls = df["__audio_url_to_analyze"].tolist()
            df_out = build_analyzed_dataframe(df, urls)
            combined_df = df_out.copy()
            combined_df.insert(0, "Source Sheet", sheet_name)
            combined_results.append(combined_df)
            df_out.to_excel(
                writer,
                sheet_name=safe_sheet_name(sheet_name, used_sheet_names),
                index=False,
            )

        if combined_results:
            all_results = pd.concat(combined_results, ignore_index=True)
            all_results.insert(0, "Overall S.No", range(1, len(all_results) + 1))
            all_results.to_excel(
                writer,
                sheet_name=safe_sheet_name("All Audio Analysis", used_sheet_names),
                index=False,
            )
    format_results_workbook(output_path)

    response = send_file(
        output_path,
        as_attachment=True,
        download_name="audio_analysis_results.xlsx",
    )

    @response.call_on_close
    def cleanup_output_file():
        if os.path.exists(output_path):
            try:
                os.remove(output_path)
            except OSError:
                pass

    return response


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
