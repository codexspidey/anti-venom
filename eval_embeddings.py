import sys
import numpy as np
try:
    from sentence_transformers import SentenceTransformer
except ImportError:
    print("sentence_transformers not installed yet")
    sys.exit(1)

model = SentenceTransformer('all-MiniLM-L6-v2')

def cos_sim(t1, t2):
    e1 = model.encode(t1, convert_to_numpy=True).astype(np.float32)
    e2 = model.encode(t2, convert_to_numpy=True).astype(np.float32)
    e1 /= np.linalg.norm(e1)
    e2 /= np.linalg.norm(e2)
    return float(np.dot(e1, e2))

pairs = [
    (
        'Symptoms: ["redis connection timeout"] | Tags: ["redis_down"]',
        'Symptoms: ["redis connection refused"] | Tags: ["redis_down"]'
    ),
    (
        'Symptoms: ["redis connection timeout"] | Tags: ["redis_down"]',
        'Symptoms: ["config file corrupted"] | Tags: ["config_error"]'
    ),
    (
        'Symptoms: ["API reports degraded status"] | Tags: ["api_degraded"]',
        'Symptoms: ["Worker failing to connect to redis"] | Tags: ["worker_unreachable"]'
    ),
    (
        'Symptoms: ["worker process exited with code 1"] | Tags: ["container_crash"]',
        'Symptoms: ["api process exited with code 137"] | Tags: ["container_crash"]'
    )
]

for p1, p2 in pairs:
    sim = cos_sim(p1, p2)
    print(f"Similarity: {sim:.4f}")
    print(f"  A: {p1}")
    print(f"  B: {p2}\n")
