# What this code does, in plain English

Everything below is read straight from the code by a parser, not written by an AI. Line numbers point at the exact code each sentence comes from. "Memory, locks and I/O" comes from a list of known names (see `patterns.py`), so treat "none found" as "none of the known ones".

6 file(s), 23 function(s).

## Watch list
Functions that allocate memory, take locks, do I/O or can crash. In an audio callback (process block) all of these are risky.

**Looks like audio-thread code** (name starts with process, render or an audio callback name):

- `Limiter.Process` (Limiter.cs, line 16): allocates memory, takes locks and can throw
- `Limiter.process` (limiter.cpp, line 14): allocates memory and takes locks
- `Limiter.process` (limiter.py, line 13): allocates memory and can throw
- `Limiter.process` (limiter.rs, line 14): allocates memory
- `Limiter.process` (limiter_v2.rs, line 18): allocates memory, takes locks and can crash

**Everything else:**

- `limiter_create` (limiter.c, line 15): allocates memory
- `Limiter.prepare` (limiter.cpp, line 10): allocates memory
- `Limiter.setThreshold` (limiter.cpp, line 29): can throw
- `load_preset` (limiter.py, line 30): does file/console/network I/O
- `Limiter.load_preset` (limiter.rs, line 36): does file/console/network I/O and can crash
- `Limiter.load_preset` (limiter_v2.rs, line 38): does file/console/network I/O and can crash

## Limiter.cs (C#)

**Limiter** (class, line 4) holds:
- `threshold`: 32-bit decimal number (`float`)
- `release`: 32-bit decimal number (`float`)
- `envelope`: 32-bit decimal number (`float`)
- `history`: list of 32-bit decimal numbers (`List<float>`)

### Limiter.Limiter
*sets up a new `Limiter`, lines 11–14, public*

**Takes in**
- `threshold`: 32-bit decimal number (`float`).

**What it sets up**
- its own `threshold` (line 13): `this.threshold = threshold`

**Memory, locks and I/O**: none found.

### Limiter.Process
*method, lines 16–32, public*

**Takes in**
- itself. It changes its own `envelope` and `history`.
- `buffer`: list of 32-bit decimal numbers (`float[]`). It changes what is in it.
- `numSamples`: whole number (`int`).

**Gives back**: nothing (`void`)

**What it changes**
- its own `envelope` (line 24): `envelope = level > envelope ? level : envelope * release`
- the contents of `buffer` (line 26): `buffer[i] *= threshold / envelope`
- its own `history` (line 30): `history.Add(envelope)`

**What it looks at**: its own `envelope` (lines 24, 25, 26, 30), `history` (line 28), `release` (line 24) and `threshold` (lines 25, 26)

**What it repeats**
- Repeats with `i` counting from 0 up to `numSamples` (not including it) (line 21)

**How it can fail**
- If `numSamples` is more than the length of `buffer`, it throws `new ArgumentOutOfRangeException(nameof(numSamples))` (line 19)

**Memory, locks and I/O**
- Takes a lock on `history` (line 28)
- May allocate memory: `history.Add(…)` (line 30)

**Other code it uses**: `Math.Abs` (line 23), `history.Add` (line 30)

### Limiter.GainReduction
*method, lines 34–37, public*

**Takes in**
- itself. It is allowed to change its own fields, but no change was found.

**Gives back**: 32-bit decimal number (`float`)
- `envelope > threshold ? threshold / envelope : 1.0f` (line 36)

**What it changes**: nothing outside itself.

**What it looks at**: its own `envelope` (line 36) and `threshold` (line 36)

**Memory, locks and I/O**: none found.

**Fixed numbers**: 1.0 (line 36)

## limiter.c (C)

**Limiter** (struct, line 6) holds:
- `threshold`: 32-bit decimal number (`float`)
- `release`: 32-bit decimal number (`float`)
- `envelope`: 32-bit decimal number (`float`)
- `history`: pointer to 32-bit decimal numbers (`float*`)

**Fixed values**: `MAX_BLOCK` = 512

**Shared global variables**: `g_instances`

### limiter_create
*function, lines 15–26, public*

**Takes in**
- `threshold`: 32-bit decimal number (`float`).

**Gives back**: pointer to `Limiter` (`Limiter*`)
- `NULL` (line 18)
- `l` (line 25)

**When it stops early**
- If `l` is missing (null), it stops early and gives back `NULL` (line 18)

**What it changes**
- the global `g_instances` (line 24): `g_instances++`

**What it looks at**: the global `g_instances` (line 24)

**Memory, locks and I/O**
- May allocate memory: `malloc(…)` (line 16)
- May allocate memory: `calloc(…)` (line 23)

**Other code it uses**: `malloc` (line 16), `calloc` (line 23)

**Fixed numbers**: `MAX_BLOCK` = 512 (line 23), 0.999 (line 21), 0.0 (line 22)

### limiter_process
*function, lines 28–44, public*

**Takes in**
- `l`: pointer to `Limiter` (`Limiter*`). It changes `envelope` inside it.
- `buffer`: pointer to 32-bit decimal numbers (`float*`). It changes what is in it.
- `num_samples`: whole number (`int`).

**Gives back**: whole number (`int`)
- `-1` (line 30)
- `0` (line 43)

**When it stops early**
- If `num_samples` is more than `MAX_BLOCK` (512), it stops early and gives back `-1` (line 30)

**What it changes**
- `envelope` inside `l` (lines 35, 37): `l->envelope = level`
- the contents of `buffer` (line 40): `buffer[i] *= l->threshold / l->envelope`

**What it looks at**: `envelope` (lines 34, 37, 39, 40), `release` (line 37) and `threshold` (lines 39, 40) inside `l`

**What it repeats**
- Repeats with `i` counting from 0 up to `num_samples` (not including it) (line 32)

**Memory, locks and I/O**: none found.

**Other code it uses**: `fabsf` (line 33)

**Fixed numbers**: `MAX_BLOCK` = 512 (line 29), -1 (line 30), 0 (line 43)

### limiter_destroy
*function, lines 46–50, public*

**Takes in**
- `l`: pointer to `Limiter` (`Limiter*`). It frees it, so the caller must not use it afterwards.

**Gives back**: nothing (`void`)

**What it changes**
- the global `g_instances` (line 49): `g_instances--`

**What it looks at**: `history` (line 47) inside `l`; the global `g_instances` (line 49)

**Memory, locks and I/O**
- Frees memory: `free(l->history)` (line 47)
- Frees memory: `free(l)` (line 48)

**Other code it uses**: `free` (lines 47, 48)

## limiter.cpp (C++)

**Limiter** (class, line 6) holds:
- `threshold_`: 32-bit decimal number (`float`)
- `release_`: 32-bit decimal number (`float`)
- `envelope_`: 32-bit decimal number (`float`)
- `scratch_`: list of 32-bit decimal numbers (`std::vector<float>`)
- `history_`: list of 32-bit decimal numbers (`std::vector<float>`)
- `mutex_`: `std::mutex`

### Limiter.Limiter
*sets up a new `Limiter`, line 8, public*

**Takes in**
- `threshold`: 32-bit decimal number (`float`).

**What it sets up**
- its own `threshold_` (line 8): `threshold_(threshold)`

**Memory, locks and I/O**: none found.

### Limiter.prepare
*method, lines 10–12, public*

**Takes in**
- itself. It changes its own `scratch_`.
- `maxBlockSize`: whole number (`int`).

**Gives back**: nothing (`void`)

**What it changes**
- its own `scratch_` (line 11): `scratch_.resize(maxBlockSize)`

**Memory, locks and I/O**
- May allocate memory: `scratch_.resize(…)` (line 11)

**Other code it uses**: `scratch_.resize` (line 11)

### Limiter.process
*method, lines 14–23, public*

**Takes in**
- itself. It changes its own `envelope_` and `history_`.
- `buffer`: pointer to 32-bit decimal numbers (`float*`). It changes what is in it.
- `numSamples`: whole number (`int`).

**Gives back**: nothing (`void`)

**What it changes**
- its own `envelope_` (line 18): `envelope_ = level > envelope_ ? level : envelope_ * release_`
- the contents of `buffer` (line 20): `buffer[i] *= threshold_ / envelope_`
- its own `history_` (line 22): `history_.push_back(envelope_)`

**What it looks at**: its own `envelope_` (lines 18, 19, 20, 22), `release_` (line 18) and `threshold_` (lines 19, 20)

**What it repeats**
- Repeats with `i` counting from 0 up to `numSamples` (not including it) (line 16)

**Memory, locks and I/O**
- Takes a lock: `std::lock_guard<std::mutex> lock(mutex_);` (line 15)
- May allocate memory: `history_.push_back(…)` (line 22)

**Other code it uses**: `std::fabs` (line 17), `history_.push_back` (line 22)

### Limiter.getGainReduction
*method, lines 25–27, public*

**Takes in**
- itself, read only (it promised not to change its own fields).

**Gives back**: 32-bit decimal number (`float`)
- `envelope_ > threshold_ ? threshold_ / envelope_ : 1.0f` (line 26)

**What it changes**: nothing outside itself.

**What it looks at**: its own `envelope_` (line 26) and `threshold_` (line 26)

**Memory, locks and I/O**: none found.

**Fixed numbers**: 1.0 (line 26)

### Limiter.setThreshold
*method, lines 29–32, public*

**Takes in**
- itself. It changes its own `threshold_`.
- `t`: 32-bit decimal number (`float`).

**Gives back**: nothing (`void`)

**What it changes**
- its own `threshold_` (line 31): `threshold_ = t`

**How it can fail**
- If `t` is at most 0.0, it throws `std::invalid_argument("threshold must be positive")` (line 30)

**Memory, locks and I/O**: none found.

**Other code it uses**: `std::invalid_argument` (line 30)

**Fixed numbers**: 0.0 (line 30)

## limiter.py (Python)

**Limiter** (class, line 6) holds:
- `threshold`
- `release`
- `envelope`
- `history`

**Fixed values**: `MAX_BLOCK` = 512

### Limiter.__init__
*sets up a new `Limiter`, lines 7–11, public*

**Takes in**
- `threshold`: decimal number (`float`).

**What it sets up**
- its own `threshold` (line 8): `self.threshold = threshold`
- its own `release` (line 9): `self.release = 0.999`
- its own `envelope` (line 10): `self.envelope = 0.0`
- its own `history` (line 11): `self.history = []`

**Memory, locks and I/O**: none found.

**Fixed numbers**: 0.999 (line 9), 0.0 (line 10)

### Limiter.process
*method, lines 13–24, public*

**Takes in**
- itself. It changes its own `envelope` and `history`.
- `buffer`: list of decimal numbers (`list[float]`). It changes what is in it.

**Gives back**: nothing (`None`)

**What it changes**
- its own `envelope` (lines 19, 21): `self.envelope = level`
- the contents of `buffer` (line 23): `buffer[i] = sample * self.threshold / self.envelope`
- its own `history` (line 24): `self.history.append(self.envelope)`

**What it looks at**: its own `envelope` (lines 18, 21, 22, 23, 24), `release` (line 21) and `threshold` (lines 22, 23)

**What it repeats**
- Repeats once for each item in `buffer` (line 16)

**How it can fail**
- If the length of `buffer` is more than `MAX_BLOCK` (512), it throws `ValueError("block too large")` (line 15)

**Memory, locks and I/O**
- May allocate memory: `history.append(…)` (line 24)

**Other code it uses**: `len` (line 14), `ValueError` (line 15), `enumerate` (line 16), `abs` (line 17), `history.append` (line 24)

**Fixed numbers**: `MAX_BLOCK` = 512 (line 14)

### Limiter.set_threshold_db
*method, lines 26–27, public*

**Takes in**
- itself. It changes its own `threshold`.
- `db`: decimal number (`float`).

**Gives back**: nothing (`None`)

**What it changes**
- its own `threshold` (line 27): `self.threshold = min(1.0, max(0.0, 10 ** (db / 20)))`

**Memory, locks and I/O**: none found.

**Other code it uses**: `min` (line 27), `max` (line 27)

**Fixed numbers**: 1.0 (line 27), 0.0 (line 27), 10 (line 27), 20 (line 27)

### load_preset
*function, lines 30–32, public*

**Takes in**
- `path`: text (`str`).

**Gives back**: `Limiter`
- `Limiter(float(f.read().strip()))` (line 32)

**What it changes**: nothing outside itself.

**Memory, locks and I/O**
- Files/console/network: `open` (line 31)

**Other code it uses**: `open` (line 31), `Limiter` (line 32), `float` (line 32), `f.read().strip` (line 32), `f.read` (line 32)

## limiter.rs (Rust)

**Limiter** (struct, line 1) holds:
- `threshold`: 32-bit decimal number (`f32`)
- `release`: 32-bit decimal number (`f32`)
- `envelope`: 32-bit decimal number (`f32`)

**Fixed values**: `MAX_BLOCK` = 512

### Limiter.new
*sets up a new `Limiter`, lines 10–12, public*

**Takes in**
- `threshold`: 32-bit decimal number (`f32`).

**Gives back**: a new `Limiter` (`Self`)
- `Limiter { threshold, release: 0.999, envelope: 0.0 }` (line 11)

**Memory, locks and I/O**: none found.

**Fixed numbers**: 0.999 (line 11), 0.0 (line 11)

### Limiter.process
*method, lines 14–30, public*

**Takes in**
- itself. It changes its own `envelope`.
- `buffer`: list of 32-bit decimal numbers (`&mut [f32]`). It changes what is in it.

**Gives back**: nothing on success, or an error (text) (`Result<(), String>`)
- `Err("block too large".to_string())` (line 16)
- `Ok(())` (line 29)

**What it changes**
- its own `envelope` (lines 21, 23): `self.envelope = level`
- the contents of `buffer` (line 26): `*sample *= self.threshold / self.envelope`

**What it looks at**: its own `envelope` (lines 20, 23, 25, 26), `release` (line 23) and `threshold` (lines 25, 26)

**What it repeats**
- Repeats once for each item in `buffer`, and may change each one (line 18)

**How it can fail**
- If the length of `buffer` is more than `MAX_BLOCK` (512), it stops early and gives back the error `Err("block too large".to_string())` (line 16)

**Memory, locks and I/O**
- May allocate memory: `"…".to_string(…)` (line 16)

**Other code it uses**: `buffer.len` (line 15), `"…".to_string` (line 16), `buffer.iter_mut` (line 18), `sample.abs` (line 19)

**Fixed numbers**: `MAX_BLOCK` = 512 (line 15)

### Limiter.set_threshold_db
*method, lines 32–34, public*

**Takes in**
- itself. It changes its own `threshold`.
- `db`: 32-bit decimal number (`f32`).

**Gives back**: nothing

**What it changes**
- its own `threshold` (line 33): `self.threshold = 10f32.powf(db / 20.0).clamp(0.0, 1.0)`

**Memory, locks and I/O**: none found.

**Other code it uses**: `10f32.powf().clamp` (line 33), `10f32.powf` (line 33)

**Fixed numbers**: 10 (line 33), 20.0 (line 33), 0.0 (line 33), 1.0 (line 33)

### Limiter.load_preset
*function, lines 36–40, public*

**Takes in**
- `path`: text (`&str`).

**Gives back**: `Limiter`
- `Limiter::new(t)` (line 39)

**What it changes**: nothing outside itself.

**How it can fail**
- Crashes (panics) if `std::fs::read_to_string()` has no value or failed (`.unwrap()`) (line 37)
- Crashes (panics) if `text.trim().parse()` has no value or failed (`.expect()`) (line 38)

**Memory, locks and I/O**
- Files/console/network: `std::fs::read_to_string` (line 37)

**Other code it uses**: `std::fs::read_to_string().unwrap` (line 37), `std::fs::read_to_string` (line 37), `text.trim().parse().expect` (line 38), `text.trim().parse` (line 38), `text.trim` (line 38), `Limiter::new` (line 39)

## limiter_v2.rs (Rust)

**Limiter** (struct, line 3) holds:
- `threshold`: 32-bit decimal number (`f32`)
- `release`: 32-bit decimal number (`f32`)
- `envelope`: 32-bit decimal number (`f32`)
- `history`: list of 32-bit decimal numbers behind a lock (`Mutex<Vec<f32>>`)

**Fixed values**: `MAX_BLOCK` = 1024

### Limiter.new
*sets up a new `Limiter`, lines 13–15, public*

**Takes in**
- `threshold`: 32-bit decimal number (`f32`).

**Gives back**: a new `Limiter` (`Self`)
- `Limiter { threshold, release: 0.999, envelope: 0.0, history…` (line 14)

**Memory, locks and I/O**: none found.

**Other code it uses**: `Mutex::new` (line 14), `Vec::new` (line 14)

**Fixed numbers**: 0.999 (line 14), 0.0 (line 14)

### Limiter.process
*method, lines 18–32, public*

**Takes in**
- itself. It changes its own `envelope` and `history`.
- `buffer`: list of 32-bit decimal numbers (`&mut [f32]`). It changes what is in it.

**Gives back**: nothing on success, or an error (text) (`Result<(), String>`)
- `Ok(())` (line 31)

**What it changes**
- its own `envelope` (lines 22, 24): `self.envelope = level`
- the contents of `buffer` (line 27): `*sample *= self.threshold / self.envelope`
- its own `history` (line 30): `self.history.lock().unwrap().push(self.envelope)`

**What it looks at**: its own `envelope` (lines 21, 24, 26, 27, 30), `history` (line 30), `release` (line 24) and `threshold` (lines 26, 27)

**What it repeats**
- Repeats once for each item in `buffer`, and may change each one (line 19)

**How it can fail**
- Crashes (panics) if `self.history.lock()` has no value or failed (`.unwrap()`) (line 30)

**Memory, locks and I/O**
- May allocate memory: `history.lock().unwrap().push(…)` (line 30)
- Takes or waits on a lock: `history.lock()` (line 30)

**Other code it uses**: `buffer.iter_mut` (line 19), `sample.abs` (line 20), `history.lock().unwrap().push` (line 30), `history.lock().unwrap` (line 30), `history.lock` (line 30)

### Limiter.set_threshold_db
*method, lines 34–36, public*

**Takes in**
- itself. It changes its own `threshold`.
- `db`: 32-bit decimal number (`f32`).

**Gives back**: nothing

**What it changes**
- its own `threshold` (line 35): `self.threshold = 10f32.powf(db / 20.0).clamp(0.0, 2.0)`

**Memory, locks and I/O**: none found.

**Other code it uses**: `10f32.powf().clamp` (line 35), `10f32.powf` (line 35)

**Fixed numbers**: 10 (line 35), 20.0 (line 35), 0.0 (line 35), 2.0 (line 35)

### Limiter.load_preset
*function, lines 38–42, public*

**Takes in**
- `path`: text (`&str`).

**Gives back**: `Limiter`
- `Limiter::new(t)` (line 41)

**What it changes**: nothing outside itself.

**How it can fail**
- Crashes (panics) if `std::fs::read_to_string()` has no value or failed (`.unwrap()`) (line 39)
- Crashes (panics) if `text.trim().parse()` has no value or failed (`.expect()`) (line 40)

**Memory, locks and I/O**
- Files/console/network: `std::fs::read_to_string` (line 39)

**Other code it uses**: `std::fs::read_to_string().unwrap` (line 39), `std::fs::read_to_string` (line 39), `text.trim().parse().expect` (line 40), `text.trim().parse` (line 40), `text.trim` (line 40), `Limiter::new` (line 41)
