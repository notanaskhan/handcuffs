import Dispatch

// F049 Rev 2 V4: prints the client's uptime clock (the `ts_ns` / `expires_ns` domain) for the brain's
// cross-language clock-domain contract test (tests/contract/test_clock_domain.py). Reads a clock; nothing else.
print(DispatchTime.now().uptimeNanoseconds)
