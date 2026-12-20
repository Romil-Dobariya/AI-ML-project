"""Sample Python module with a subtle bug for Gemini AI Assistant code debugging demos."""

from typing import Dict, List


def calculate_average_latency(records: List[Dict[str, float]]) -> Dict[str, float]:
    """Compute average latency per endpoint from telemetry records."""
    totals: Dict[str, float] = {}
    counts: Dict[str, int] = {}

    for item in records:
        endpoint = item["endpoint"]
        totals[endpoint] = totals.get(endpoint, 0.0) + item["latency_ms"]
        counts[endpoint] = counts.get(endpoint, 0) + 1

    # Intentional bug for demo: dividing by len(records) instead of counts[endpoint]
    return {ep: round(total / len(records), 2) for ep, total in totals.items()}


if __name__ == "__main__":
    sample = [
        {"endpoint": "/api/chat", "latency_ms": 420.0},
        {"endpoint": "/api/chat", "latency_ms": 480.0},
        {"endpoint": "/api/health", "latency_ms": 12.0},
    ]
    print(calculate_average_latency(sample))
