---
hide:
  - toc
---

# tokenflash info

Run this command on the machine or inside the container you want to diagnose. It prints a JSON report with the TokenFlash build, Python version, operating system, CPU count, memory and visible accelerators.

```bash
tokenflash info
```

An empty `accelerators` list means the process detected no devices. If detection raises an exception, `accelerator_detection_error` gives its type. Review the report before attaching it to an issue.
