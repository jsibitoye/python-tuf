# HTTP response cleanup checks

These tests exercise python-tuf PR [3063](https://github.com/theupdateframework/python-tuf/pull/3063) against a local HTTP/1.1 server. They use real urllib3 requests and responses, with a one-connection blocking pool and a 0.2-second pool-acquisition timeout. The bounded pool is a test configuration, not the fetcher's default configuration. No external service is contacted.

The test file is `tests/test_stream_pool_lifecycle_review.py`. Run it from the repository root with `python -m unittest -v tests.test_stream_pool_lifecycle_review` after installing the project and `requirements/test.txt`.

At PR commit `e1b60a85f54b2335da60f3040a00c3c62e724ade`, six of the eight cases pass. Full reads, closing before the first read, closing after a partial read, length-limit rejection, corrupt gzip and truncated responses all allow the next download to succeed. The error cases also check the expected exception type and, for decoding and truncation, the underlying cause.

Both 404 cases still fail on the following request: one response has a body and one has an empty body. The initial request raises `DownloadHTTPError(404)` as expected, but the next request raises `DownloadError` caused by urllib3's `EmptyPoolError`. The HTTP-error branch closes the response without returning its connection slot to the pool.

With the fetcher source files from base commit `7fda3fe7c9fb8b3346b08afc213f26a4bb819add`, five cases fail: closing before the first read, error normalization for corrupt gzip and truncated bodies, and both 404 cases. The 404 behavior therefore predates this PR.

Changing the HTTP-error branch's `response.close()` call to `_discard_response(response)` locally makes all eight cases pass. The full suite, including these eight additional tests, then passes all 224 tests. That production change is not included in this artifact commit; the committed tests preserve the observable behavior at the reviewed PR revision.

Validation used Windows, CPython 3.12.16 and urllib3 2.8.0. Ruff's checks and formatting check pass for the additional test file.
