# Rule check

✘ BROKEN   Limiter.process must be real-time safe.
             Limiter.cs:19 `Limiter.Process`: If `numSamples` is more than the length of `buffer`, it throws `new ArgumentOutOfRangeException(nameof(numSamples))` — `throw new ArgumentOutOfRangeException(nameof(numSamples));`
             Limiter.cs:28 `Limiter.Process`: takes a lock on `history` — `lock (history)`
             Limiter.cs:30 `Limiter.Process`: may allocate memory: `history.Add(…)` — `history.Add(envelope)`
             limiter.cpp:15 `Limiter.process`: takes a lock: `std::lock_guard<std::mutex> lock(mutex_);`
             limiter.cpp:22 `Limiter.process`: may allocate memory: `history_.push_back(…)` — `history_.push_back(envelope_)`
             limiter.py:15 `Limiter.process`: If the length of `buffer` is more than `MAX_BLOCK` (512), it throws `ValueError("block too large")` — `raise ValueError("block too large")`
             limiter.py:24 `Limiter.process`: may allocate memory: `history.append(…)` — `self.history.append(self.envelope)`
             limiter.rs:16 `Limiter.process`: may allocate memory: `"…".to_string(…)` — `"block too large".to_string()`
             limiter_v2.rs:30 `Limiter.process`: may allocate memory: `history.lock().unwrap().push(…)` — `self.history.lock().unwrap().push(self.envelope)`
             limiter_v2.rs:30 `Limiter.process`: crashes (panics) if `self.history.lock()` has no value or failed (`.unwrap()`) — `self.history.lock().unwrap()`
             limiter_v2.rs:30 `Limiter.process`: takes or waits on a lock: `history.lock()` — `self.history.lock()`
✘ BROKEN   *process* must not lock.
             Limiter.cs:28 `Limiter.Process`: takes a lock on `history` — `lock (history)`
             limiter.cpp:15 `Limiter.process`: takes a lock: `std::lock_guard<std::mutex> lock(mutex_);`
             limiter_v2.rs:30 `Limiter.process`: takes or waits on a lock: `history.lock()` — `self.history.lock()`
✘ BROKEN   *process* must not allocate memory.
             Limiter.cs:30 `Limiter.Process`: may allocate memory: `history.Add(…)` — `history.Add(envelope)`
             limiter.cpp:22 `Limiter.process`: may allocate memory: `history_.push_back(…)` — `history_.push_back(envelope_)`
             limiter.py:24 `Limiter.process`: may allocate memory: `history.append(…)` — `self.history.append(self.envelope)`
             limiter.rs:16 `Limiter.process`: may allocate memory: `"…".to_string(…)` — `"block too large".to_string()`
             limiter_v2.rs:30 `Limiter.process`: may allocate memory: `history.lock().unwrap().push(…)` — `self.history.lock().unwrap().push(self.envelope)`
✘ BROKEN   Limiter.process only changes buffer and envelope.
             Limiter.cs:30 `Limiter.Process`: changes its own `history` — `history.Add(envelope)`
             limiter.cpp:18 `Limiter.process`: changes its own `envelope_` — `envelope_ = level > envelope_ ? level : envelope_ * release_`
             limiter.cpp:22 `Limiter.process`: changes its own `history_` — `history_.push_back(envelope_)`
             limiter.py:24 `Limiter.process`: changes its own `history` — `self.history.append(self.envelope)`
             limiter_v2.rs:30 `Limiter.process`: changes its own `history` — `self.history.lock().unwrap().push(self.envelope)`
✔ KEPT     Limiter.set_threshold_db must not change buffer.
             checked: Limiter.set_threshold_db
✔ KEPT     limiter_process must not call malloc.
             checked: limiter_process
✘ BROKEN   load_preset must not crash.
             limiter.rs:37 `Limiter.load_preset`: crashes (panics) if `std::fs::read_to_string()` has no value or failed (`.unwrap()`) — `std::fs::read_to_string(path).unwrap()`
             limiter.rs:38 `Limiter.load_preset`: crashes (panics) if `text.trim().parse()` has no value or failed (`.expect()`) — `text.trim().parse().expect("bad preset")`
             limiter_v2.rs:39 `Limiter.load_preset`: crashes (panics) if `std::fs::read_to_string()` has no value or failed (`.unwrap()`) — `std::fs::read_to_string(path).unwrap()`
             limiter_v2.rs:40 `Limiter.load_preset`: crashes (panics) if `text.trim().parse()` has no value or failed (`.expect()`) — `text.trim().parse().expect("bad preset")`
? UNCLEAR  Limiter.process should sound warm.
             OpenPlain does not understand this rule yet (run `openplain rules` for the list)

2 of 8 rules kept.
