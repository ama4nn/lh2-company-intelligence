"""Prints the fake Sheet and row counts. Usage: python tests/show_sheet.py out/sheet.csv"""
import csv
import sys

rows = list(csv.DictReader(open(sys.argv[1], encoding="utf-8"), restval=""))
for r in rows:
    print(f"{r['Company'][:12]:<13}{r['Website'][:30]:<31}{r['Status']:<14}{r['Verdict']:<22}"
          f"{r['Route']:<13}{r['Score']:<6}{r['Notes'][:230]!r}")
