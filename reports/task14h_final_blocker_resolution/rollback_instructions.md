# TASK 14H — ROLLBACK INSTRUCTIONS

To revert all TASK 14H changes back to the post-TASK-14G baseline stored in `.codex_backups/task14h_before/`:

```powershell
Set-Location "d:\ADMIN\Documents\Nhận dạng biển số xe vi phạm vượt đèn đỏ"

Copy-Item ".codex_backups\task14h_before\app.py" "app.py" -Force
Copy-Item ".codex_backups\task14h_before\source__media_analysis.py" "source\media_analysis.py" -Force
Copy-Item ".codex_backups\task14h_before\templates__index.html" "templates\index.html" -Force

Remove-Item "scripts\run_regression.py" -Force -ErrorAction SilentlyContinue
```

Verify rollback:
```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
