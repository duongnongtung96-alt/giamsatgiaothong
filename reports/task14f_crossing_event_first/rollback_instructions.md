# TASK 14F — ROLLBACK INSTRUCTIONS

To revert all TASK 14F changes back to the post-TASK-14E baseline stored in `.codex_backups/task14f_before/`:

```powershell
Set-Location "d:\ADMIN\Documents\Nhận dạng biển số xe vi phạm vượt đèn đỏ"

Copy-Item ".codex_backups\task14f_before\app.py" "app.py" -Force
Copy-Item ".codex_backups\task14f_before\source__media_analysis.py" "source\media_analysis.py" -Force
Copy-Item ".codex_backups\task14f_before\templates__index.html" "templates\index.html" -Force

Remove-Item "source\crossing_gate.py" -Force -ErrorAction SilentlyContinue
Remove-Item "source\event_classifier.py" -Force -ErrorAction SilentlyContinue
Remove-Item "source\stop_line_background.py" -Force -ErrorAction SilentlyContinue
Remove-Item "tests\test_task14f_crossing_gate.py" -Force -ErrorAction SilentlyContinue
```

Verify rollback:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
