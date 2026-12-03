"""Known names that mean something specific.

These lists are how OpenPlain recognises memory allocation, locks, I/O and
crashes. They are plain data on purpose: if your codebase has its own
allocator or logging function, add it here and every report and rule
check picks it up.

Matching is on the last part of a call (``push_back`` in
``history_.push_back``) unless the entry contains ``::`` or ``.``, in which
case the end of the full call has to match (``std::fs::read_to_string``).
"""

ALLOC = {
    "c": {"malloc", "calloc", "realloc", "strdup", "strndup", "aligned_alloc",
          "posix_memalign", "asprintf"},
    "cpp": {"malloc", "calloc", "realloc", "strdup", "push_back", "emplace_back",
            "push_front", "emplace_front", "resize", "reserve", "insert", "emplace",
            "make_unique", "make_shared", "std::to_string", "substr", "append",
            "assign", "shrink_to_fit"},
    "rust": {"Box::new", "Rc::new", "Arc::new", "Vec::with_capacity", "String::from",
             "String::with_capacity", "to_string", "to_owned", "to_vec", "collect",
             "push", "push_str", "extend", "extend_from_slice", "insert", "resize",
             "reserve", "clone", "vec!", "format!"},
    "csharp": {"ToList", "ToArray", "ToDictionary", "Add", "AddRange", "Insert",
               "string.Format", "String.Format", "string.Concat", "String.Concat",
               "ToString", "Select", "Where", "OrderBy", "Resize"},
    "python": {"append", "extend", "insert", "list", "dict", "set", "copy",
               "deepcopy", "bytearray"},
}

FREE = {
    "c": {"free"},
    "cpp": {"free"},
    "rust": {"drop"},
    "csharp": {"Dispose"},
    "python": set(),
}

LOCK = {
    "c": {"pthread_mutex_lock", "pthread_rwlock_rdlock", "pthread_rwlock_wrlock",
          "mtx_lock", "EnterCriticalSection", "sem_wait"},
    "cpp": {"lock", "try_lock", "pthread_mutex_lock", "std::lock", "wait",
            "EnterCriticalSection"},
    "rust": {"lock", "try_lock", "wait", "recv"},
    "csharp": {"Monitor.Enter", "Monitor.TryEnter", "WaitOne", "Wait", "EnterReadLock",
               "EnterWriteLock"},
    "python": {"acquire"},
}

# C++ local variables whose type takes a lock just by existing
LOCK_TYPES = ("lock_guard", "unique_lock", "scoped_lock", "shared_lock",
              "ScopedLock", "ScopedReadLock", "ScopedWriteLock", "SpinLock::ScopedLockType",
              "GenericScopedLock")

# C++ local variables whose type usually allocates when given a size or contents
ALLOC_TYPES = ("std::vector", "std::string", "std::map", "std::unordered_map",
               "std::set", "std::list", "std::deque", "std::function", "juce::String",
               "juce::Array", "juce::AudioBuffer", "juce::HeapBlock")

IO = {
    "c": {"printf", "fprintf", "puts", "fputs", "fopen", "fread", "fwrite", "fclose",
          "fgets", "scanf", "fscanf", "getline", "read", "write", "open", "close", "send",
          "recv", "socket", "connect", "perror"},
    "cpp": {"printf", "fprintf", "puts", "fopen", "fread", "fwrite", "fclose",
            "std::cout", "std::cerr", "std::clog", "std::cin", "std::getline",
            "DBG", "Logger::writeToLog", "writeToLog"},
    "rust": {"println!", "print!", "eprintln!", "eprint!", "dbg!", "write!", "writeln!",
             "std::fs::read_to_string", "std::fs::read", "std::fs::write",
             "fs::read_to_string", "fs::read", "fs::write", "File::open", "File::create",
             "read_to_string", "write_all", "read_line", "TcpStream::connect",
             "stdin", "stdout", "stderr"},
    "csharp": {"Console.WriteLine", "Console.Write", "Console.ReadLine",
               "Debug.WriteLine", "Debug.Log", "File.ReadAllText", "File.WriteAllText",
               "File.ReadAllBytes", "File.WriteAllBytes", "File.Open", "File.Exists",
               "StreamReader", "StreamWriter", "HttpClient", "GetAsync", "PostAsync"},
    "python": {"print", "open", "input", "requests.get", "requests.post", "urlopen",
               "socket", "read_text", "write_text"},
}

# C++ / C# variable types that mean file or console I/O when you make one
IO_TYPES = ("std::ifstream", "std::ofstream", "std::fstream", "FileStream",
            "StreamReader", "StreamWriter", "juce::FileOutputStream", "juce::FileInputStream")

PANIC = {
    "c": {"abort", "exit", "_Exit", "quick_exit", "assert"},
    "cpp": {"abort", "exit", "std::abort", "std::exit", "std::terminate", "assert",
            "jassert", "jassertfalse"},  # assert/jassert are reported as debug-only checks
    "rust": {"panic!", "unreachable!", "todo!", "unimplemented!", "assert!",
             "assert_eq!", "assert_ne!", "std::process::exit", "process::exit",
             "unwrap", "expect"},
    "csharp": {"Environment.Exit", "Environment.FailFast", "Debug.Assert", "Trace.Assert"},
    "python": {"sys.exit", "exit", "quit", "os._exit"},
}

# calls that take a lambda/closure and run it later or on another thread. Code inside such a
# lambda is reported as handed off, not as part of the function (so it doesn't count against
# real-time rules). Any call whose name contains "async" or "later" counts too.
DEFERRED = {"callAsync", "MessageManager::callAsync", "callAfterDelay", "Timer::callAfterDelay",
            "postMessage", "triggerAsyncUpdate", "std::async", "std::thread", "std::jthread",
            "thread::spawn", "spawn", "tokio::spawn", "spawn_blocking", "spawn_local",
            "Task.Run", "QueueUserWorkItem", "BeginInvoke", "InvokeAsync", "dispatch_async",
            "addJob", "setTimeout", "run_in_executor", "call_soon", "call_soon_threadsafe",
            "create_task", "Thread", "launchThread", "startTimer"}

# checks that only run in debug builds (switched off in release builds)
DEBUG_ONLY = {"jassert", "jassertfalse", "assert", "debug_assert!", "debug_assert_eq!",
              "debug_assert_ne!", "Debug.Assert", "DBG_ASSERT"}

# namespaces that are never an SDK class: `std::abs()` must not be matched to some SDK's `abs()`
STD_NAMESPACES = {"std", "boost", "core", "alloc", "System", "Math", "os", "sys", "Microsoft",
                  "chrono", "this_thread", "ranges", "views", "filesystem", "Vec", "String",
                  "Box", "Rc", "Arc", "Option", "Result", "mem", "ptr", "f32", "f64", "i32",
                  "usize", "u32", "u64", "i64"}

# method calls that change the thing they are called on
MUTATING = {
    "c": set(),
    "cpp": {"push_back", "emplace_back", "push_front", "pop_back", "pop_front", "insert",
            "erase", "clear", "resize", "reserve", "assign", "swap", "emplace", "append",
            "set", "store", "fill", "reset", "add", "remove", "setSize", "clear",
            "applyGain", "copyFrom", "addFrom", "setSample"},
    "rust": {"push", "pop", "insert", "remove", "clear", "extend", "truncate", "resize",
             "push_str", "sort", "sort_by", "reverse", "fill", "swap", "retain", "drain",
             "append", "set", "store", "copy_from_slice", "clone_from_slice"},
    "csharp": {"Add", "AddRange", "Insert", "Remove", "RemoveAt", "Clear", "Sort",
               "Reverse", "Enqueue", "Dequeue", "Push", "Pop", "Set"},
    "python": {"append", "extend", "insert", "pop", "remove", "clear", "sort", "reverse",
               "update", "add", "discard", "setdefault", "popitem", "fill"},
}

# calls that are plumbing rather than behaviour: left out of the "uses" list
QUIET_CALLS = {
    "rust": {"Ok", "Err", "Some", "None"},
    "csharp": {"nameof"},
    "python": set(),
    "c": {"sizeof"},
    "cpp": set(),
}


_TABLES = {"alloc": ALLOC, "free": FREE, "lock": LOCK, "io": IO, "panic": PANIC,
           "mutating": MUTATING}
_SETS = {"deferred": DEFERRED}


def apply_config(cfg: dict) -> None:
    """Add a project's own names from .openplain/config.json, e.g.
    {"io": ["logln", "traceln"], "alloc": ["runOnMsgThreadAsync"], "lock": ["LockByID"],
     "ignore_macros": ["MY_EXPORT"]}
    Names apply to every language."""
    for key, names in cfg.items():
        table = _TABLES.get(key)
        if table is not None:
            for lang in table:
                table[lang].update(names)
        if key in _SETS:
            _SETS[key].update(names)
    if cfg.get("ignore_macros"):
        from .preprocess import add_ignored
        add_ignored(cfg["ignore_macros"])


def load_project_patterns(path: str) -> None:
    import json
    with open(path, encoding="utf8") as fh:
        apply_config(json.load(fh))


def fingerprint_data() -> dict:
    """Everything that changes what the SDK summary would say (used for the cache key)."""
    from .preprocess import _EXTRA
    data = {k: {lang: sorted(v) for lang, v in t.items()} for k, t in _TABLES.items()}
    data["ignore_macros"] = sorted(_EXTRA)
    data["deferred"] = sorted(DEFERRED)
    return data


def matches(name: str, table: set[str]) -> str | None:
    """Return the table entry that the call ``name`` matches, if any."""
    import re
    name = re.sub(r"::<.*>$", "", name)
    while re.search(r"<[^<>]*>", name):
        name = re.sub(r"<[^<>]*>", "", name)
    last = name.replace("::", ".").split(".")[-1]
    for entry in table:
        if "::" in entry or "." in entry:
            norm_entry = entry.replace("::", ".")
            norm_name = name.replace("::", ".")
            if norm_name == norm_entry or norm_name.endswith("." + norm_entry):
                return entry
        elif last == entry:
            return entry
    return None
