# TASK 14H BLOCKER C — FULL REGRESSION EXIT CODE 1 AUDIT & FIX

## 1. Hiện tượng ghi nhận ở TASK 14G
- Khi chạy Full Regression trong PowerShell 5.1 bằng lệnh:
  ```powershell
  .\.venv\Scripts\python.exe -m unittest discover -s tests -v 2>&1 | Tee-Object -FilePath "reports\task14g_upload_geometry_review\final_test_results.txt"
  ```
- Kết quả cuối log ghi: `Ran 328 tests in 21.520s — OK` (`0` failures, `0` errors), nhưng tiến trình shell trả `Command exited with code 1`.

## 2. Xác định nguyên nhân gốc (Phân loại A — Lỗi ở wrapper/harness PowerShell 5.1)
1. Thư viện chuẩn `unittest.TextTestRunner` của Python ghi toàn bộ tiến độ kiểm thử (`test_... ok`, `Ran N tests`, `OK`) ra luồng **`stderr`** (không phải `stdout`).
2. Trong Windows PowerShell 5.1, khi chuyển hướng `stderr` của một tiến trình native sang pipeline (`2>&1 | Tee-Object`), dòng `stderr` đầu tiên bị PowerShell bọc thành `System.Management.Automation.RemoteException` (`NativeCommandError`), khiến cờ trạng thái `$?` chuyển thành `False` và tiến trình PowerShell kết thúc với **exit code 1** ngay cả khi tiến trình Python kết thúc với **`$LASTEXITCODE = 0`**.
3. Đã kiểm chứng thực nghiệm trực tiếp không qua `2>&1 | Tee-Object`:
   ```powershell
   .\.venv\Scripts\python.exe -m unittest tests.test_task14g_upload_geometry_review
   # Ran 3 tests in 0.103s -> OK -> DIRECT_PY_LASTEXITCODE=0
   ```

## 3. Khắc phục triệt để (KHÔNG dùng `|| true`, KHÔNG che giấu lỗi)
- Xây dựng runner chuẩn **`scripts/run_regression.py`**:
  - Chạy trực tiếp `unittest.defaultTestLoader.discover("tests")` trong Python.
  - Ghi toàn bộ log chi tiết nguyên bản ra file `--output` (`final_test_results.txt`).
  - In bảng tổng hợp chính xác (`Total collected`, `Tests run`, `Passed`, `Failed`, `Errors`, `Skipped`, `ACTUAL_EXIT_CODE`) ra **`stdout`**.
  - Trả về đúng mã thoát thật của bộ test: `0` **chỉ khi** `len(failures) == 0 and len(errors) == 0`; trả `1` nếu có bất kỳ failure hoặc error nào.
