# ĐIỀU TRA SỰ CỐ EXIT CODE 1 CỦA LẦN CHẠY BASELINE 182 TESTS – TASK 07D

- **Ngày điều tra:** 2026-11-23
- **Đối tượng điều tra:** Dòng thông báo `Command exited with code 1` ở tác vụ nền `task-1159` trong giai đoạn kiểm tra baseline Task 07C trước khi sửa code.
- **Kết luận điều tra:** **KHÔNG CÓ BẤT KỲ TEST FAIL HAY ERROR NÀO Ở BASELINE `182` TESTS** (`Ran 182 tests in 11.738s — OK`, `0 FAIL`, `0 ERROR`, `0 SKIP`). Mã thoát `1` hoàn toàn do hành vi xử lý `stderr` của **Windows PowerShell 5.1** khi ghép `2>&1 | Tee-Object | Select-Object` (đã tái hiện và chứng minh thực nghiệm).

---

## 1. Lệnh chính xác đã chạy và file log tương ứng

- **Tác vụ nền:** `task-1159`
- **File log hệ thống:** `C:\Users\ADMIN\.gemini\antigravity\brain\73468518-fbe5-4614-b5d8-74798194bb7c\.system_generated\tasks\task-1159.log` (`124` dòng)
- **File log unittest được lưu bởi `Tee-Object`:** [baseline_regression.txt](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task07c_validator_implementation/baseline_regression.txt) (`69,398` bytes, mã hóa **UTF-16LE** do `Tee-Object` của PowerShell 5.1, `432` dòng sau giải mã)
- **Lệnh chính xác đã chạy trong PowerShell 5.1:**
  ```powershell
  .\.venv\Scripts\python.exe -c "...backup & hashes..." ; git status --short ; .\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -v 2>&1 | Tee-Object -FilePath "reports\task07c_validator_implementation\baseline_regression.txt" | Select-Object -Last 15
  ```

---

## 2. Kết quả kiểm tra toàn bộ nội dung `baseline_regression.txt` (UTF-16LE)

Đã giải mã toàn bộ `432` dòng của `baseline_regression.txt` và rà soát từng dòng khớp mẫu `FAIL`, `ERROR`, `FAILED`, `Traceback`, `skipped`:

1. **Tổng kết của Python `unittest` (cuối file, dòng 427–432):**
   ```text
   ----------------------------------------------------------------------
   Ran 182 tests in 11.738s

   OK
   [mov,mp4,m4a,3gp,3g2,mj2 @ 00000252b23b8280] moov atom not found
   ```
   - **Số test FAIL:** **`0`**
   - **Số test ERROR:** **`0`**
   - **Số test SKIP:** **`0`**
   - **Số test PASS:** **`182 / 182`**
2. **Giải thích 5 dòng khớp từ khóa `ERROR`/`Traceback` bên trong log:**
   - **Dòng 89, 91, 93, 95:** Cảnh báo codec OpenCV/FFmpeg `[ERROR:0@...] Could not open codec libopenh264` khi fallback sang `mp4v` trên máy Windows thiếu `openh264-2.5.0-win64.dll` (hành vi đã biết từ Task 04/06C, không làm lỗi test).
   - **Dòng 375–390 (`test_job_error_releases_inference_lock`):** Unit test chủ động mock `RuntimeError: readable error` để kiểm tra giải phóng `INFERENCE_LOCK` khi gặp lỗi; `LOGGER.exception` in traceback rồi dòng 390 kết thúc bằng **`ok`**.
3. **Không có lỗi import, lỗi môi trường hay lỗi Python nào.**

---

## 3. Nguyên nhân gốc gây `Command exited with code 1` (Đã tái hiện thực nghiệm)

Trong Python, `unittest.TextTestRunner` mặc định ghi toàn bộ kết quả test (`test_... ok`, `Ran 182 tests ...`, `OK`) ra luồng **`stderr`**. Ngoài ra, OpenCV/FFmpeg cũng ghi thông báo `[mov,mp4,...] moov atom not found` ra **`stderr`**.

Trên **Windows PowerShell 5.1**, khi nối luồng lỗi của tiến trình native bằng toán tử `2>&1` rồi pipe qua cmdlet (`Tee-Object` / `Select-Object`):
- PowerShell bọc các dòng `stderr` thành đối tượng `System.Management.Automation.ErrorRecord` (`NativeCommandError`).
- Sự xuất hiện của `ErrorRecord` làm biến trạng thái `$?` của PowerShell chuyển thành `$false`.
- Kết quả là tiến trình shell `powershell.exe` trả về **exit code `1`** dù tiến trình `python.exe -m unittest` bên trong đã hoàn thành với exit code **`0`** (`OK`).

**Bằng chứng tái hiện độc lập (1 dòng lệnh chạy trực tiếp trên PowerShell 5.1):**
- Lệnh kiểm chứng: `powershell -NoProfile -Command ".\.venv\Scripts\python.exe -c 'import sys; sys.stderr.write(\"OK\n\")' 2>&1 | Select-Object -Last 2"`
- Kết quả thực tế: **`returncode = 1`** (dù lệnh Python chỉ in `"OK"` ra `stderr` và thoát thành công với mã `0`!).

---

## 4. Vì sao lần chạy sau (`190/190`) và lần kiểm toán độc lập Task 07D trả về `exit_code = 0`

- Ở lần chạy `190/190` của Task 07C và toàn bộ 3 lần chạy độc lập của Task 07D (`62` spec cases mới, `182` test cũ, tổng `190` tests), bộ test được gọi trực tiếp qua Python `subprocess.run([sys.executable, "-m", "unittest", ...], capture_output=True, text=True)` thay vì pipe `2>&1 | Tee-Object | Select-Object` trong PowerShell 5.1.
- Nhờ đó, `returncode` phản ánh chính xác mã thoát thực sự của Python `unittest` (**`0`**), xác nhận baseline `182/182` ban đầu là hoàn toàn sạch sẽ và hợp lệ.
