# Watching the server

`GET /health/live` says that the program runs, `GET /health/ready` whether the database answers and what the operator should put right.
`GET /api/v1/ops/metrics` gives numbers in the format of Prometheus. The platform team can open it signed in. A monitoring system needs `METRICS_TOKEN`
(at least 16 characters), which is good for nothing else.

```yaml
scrape_configs:
  - job_name: omnispace
    metrics_path: /api/v1/ops/metrics
    authorization: { credentials: "the value of METRICS_TOKEN" }
    static_configs: [{ targets: ["omnispace:8000"] }]
```

| Name | What it is |
|---|---|
| `omnispace_request_seconds` | How long requests took, by method, pattern of the address and kind of answer |
| `omnispace_model_seconds` | How long language models took, by service and model, and whether they answered |
| `omnispace_database_ok`, `omnispace_problems` | The same as `/health/ready` |
| `omnispace_job_age_seconds`, `omnispace_job_ok` | When each regular job last ran, and whether it went well |

Useful warnings: `omnispace_database_ok == 0`, `omnispace_job_ok == 0`, more than 1% of requests with `status="5xx"`, and
`histogram_quantile(0.95, sum by (le) (rate(omnispace_request_seconds_bucket[5m]))) > 1`.

Institutions, people and what was asked are never in these numbers. They are counted in the memory of each worker since it started: with several workers, a scrape
reaches one of them, so for exact sums let one worker run or scrape each one by itself. No monitoring system comes with OmniSpace, and these lines were checked by a
test of the format, not with a real Prometheus.
