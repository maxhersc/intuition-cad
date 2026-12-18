"""TEMPORARY, removed before merging: shows that one failing module closes the gate."""
from _harness import check, report

check("this fails on purpose", False)
raise SystemExit(report(min_checks=1))
