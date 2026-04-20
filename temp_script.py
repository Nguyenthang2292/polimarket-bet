import sys

path = "docs/2026-04-20-multi-agent-framework-design.md"
mojibake_signatures = ["Ã", "Â", "Ä‘", "â€”", "â†’", "â”", "ðŸ", "ï¸\u008f", "\uFFFD", "á»", "khÃ", "KhÃ"]

try:
    with open(path, "r", encoding="utf-8") as f:
        content = f.read()
    
    start_index = content.find("## Part 3")
    if start_index == -1:
        print("## Part 3 not found")
        sys.exit(0)
    
    sliced_content = content[start_index:]
    
    counts = {}
    all_zero = True
    for sig in mojibake_signatures:
        count = sliced_content.count(sig)
        counts[sig] = count
        if count > 0:
            all_zero = False
    
    for sig, count in counts.items():
        print(f"{sig}: {count}")
    
    print(f"All zero: {all_zero}")

except FileNotFoundError:
    print(f"File {path} not found")
