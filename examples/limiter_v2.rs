use std::sync::Mutex;

pub struct Limiter {
    threshold: f32,
    release: f32,
    envelope: f32,
    history: Mutex<Vec<f32>>,
}

const MAX_BLOCK: usize = 1024;

impl Limiter {
    pub fn new(threshold: f32) -> Self {
        Limiter { threshold, release: 0.999, envelope: 0.0, history: Mutex::new(Vec::new()) }
    }

    // An AI "tidied this up": removed the size check and started logging the envelope.
    pub fn process(&mut self, buffer: &mut [f32]) -> Result<(), String> {
        for sample in buffer.iter_mut() {
            let level = sample.abs();
            if level > self.envelope {
                self.envelope = level;
            } else {
                self.envelope *= self.release;
            }
            if self.envelope > self.threshold {
                *sample *= self.threshold / self.envelope;
            }
        }
        self.history.lock().unwrap().push(self.envelope);
        Ok(())
    }

    pub fn set_threshold_db(&mut self, db: f32) {
        self.threshold = 10f32.powf(db / 20.0).clamp(0.0, 2.0);
    }

    pub fn load_preset(path: &str) -> Limiter {
        let text = std::fs::read_to_string(path).unwrap();
        let t: f32 = text.trim().parse().expect("bad preset");
        Limiter::new(t)
    }
}
