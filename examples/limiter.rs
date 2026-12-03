pub struct Limiter {
    threshold: f32,
    release: f32,
    envelope: f32,
}

const MAX_BLOCK: usize = 512;

impl Limiter {
    pub fn new(threshold: f32) -> Self {
        Limiter { threshold, release: 0.999, envelope: 0.0 }
    }

    pub fn process(&mut self, buffer: &mut [f32]) -> Result<(), String> {
        if buffer.len() > MAX_BLOCK {
            return Err("block too large".to_string());
        }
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
        Ok(())
    }

    pub fn set_threshold_db(&mut self, db: f32) {
        self.threshold = 10f32.powf(db / 20.0).clamp(0.0, 1.0);
    }

    pub fn load_preset(path: &str) -> Limiter {
        let text = std::fs::read_to_string(path).unwrap();
        let t: f32 = text.trim().parse().expect("bad preset");
        Limiter::new(t)
    }
}
