with open(r'C:\claudepro\Retail Operation\backend\database\db.py', 'r') as f:
    lines = f.readlines()
for i, line in enumerate(lines, 1):
    if '"""' in line:
        print(f"Line {i}: {repr(line)}")