using System;
using System.Collections.Generic;

public class Limiter
{
    private float threshold;
    private float release = 0.999f;
    private float envelope;
    private readonly List<float> history = new List<float>();

    public Limiter(float threshold)
    {
        this.threshold = threshold;
    }

    public void Process(float[] buffer, int numSamples)
    {
        if (numSamples > buffer.Length)
            throw new ArgumentOutOfRangeException(nameof(numSamples));

        for (int i = 0; i < numSamples; i++)
        {
            float level = Math.Abs(buffer[i]);
            envelope = level > envelope ? level : envelope * release;
            if (envelope > threshold)
                buffer[i] *= threshold / envelope;
        }
        lock (history)
        {
            history.Add(envelope);
        }
    }

    public float GainReduction()
    {
        return envelope > threshold ? threshold / envelope : 1.0f;
    }
}
