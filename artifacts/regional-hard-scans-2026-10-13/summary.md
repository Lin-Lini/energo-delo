# Regional scan experiment

Assistant labels; independent human review pending.

- rules:tesseract: {"correct_present": 24, "correct_absence": 10, "abstained": 6}
- rules:apple-vision: {"correct_present": 25, "correct_absence": 10, "abstained": 5}
- rules:easyocr: {"correct_present": 17, "abstained": 17, "correct_absence": 6}
- rules:tesseract-osd: {"correct_present": 24, "correct_absence": 10, "abstained": 6}
- rules:easyocr-osd: {"correct_present": 18, "abstained": 13, "correct_absence": 7, "wrong": 2}
- proxy-qwen:tesseract: {"wrong": 1, "correct_present": 3, "correct_absence": 1, "not_run": 5}
- proxy-qwen:apple-vision: {"failed": 5, "not_run": 5}
