# What changed, in plain English

## Data
- ⚠ fixed value `MAX_BLOCK` changed: 512 → 1024
- `Limiter` now also holds `history` (list of 32-bit decimal numbers behind a lock)

## Limiter.new
- can now give back `Limiter { threshold, release: 0.999, envelope: 0.0, history…` (line 14)
- no longer gives back `Limiter { threshold, release: 0.999, envelope: 0.0 }`
- now also uses `Mutex::new`, `Vec::new`

## Limiter.process
- ⚠ now takes or waits on a lock: `history.lock()` (line 30)
- ⚠ now may allocate memory: `history.lock().unwrap().push(…)` (line 30)
- no longer may allocate memory: `"…".to_string(…)`
- ⚠ new way to crash: crashes (panics) if `self.history.lock()` has no value or failed (`.unwrap()`) (line 30)
- error path removed: If the length of `buffer` is more than `MAX_BLOCK` (512), it stops early and gives back the error `Err("block too large".to_string())`
- now changes its own `history` (line 30)
- no longer gives back `Err("block too large".to_string())`
- fixed number removed: `MAX_BLOCK` = 512
- now looks at its own `history` (line 30)
- now also uses `history.lock().unwrap().push`, `history.lock().unwrap`, `history.lock`
- no longer uses `buffer.len`, `"…".to_string`

## Limiter.set_threshold_db
- a fixed number changed: 1.0 → 2.0 (line 35)
