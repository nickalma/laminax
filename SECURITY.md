# Security

LAMINAX runs on your own computer. The interface (`python laminax.py gui`) is a web server that listens only
on `127.0.0.1`, checks the `Host` header against DNS rebinding and requires a custom header on every write,
so other websites open in your browser cannot drive it. Nothing is uploaded anywhere.

Project files can point to any STL, G-code or material file the user can read, and results are written to
the work folder or the `results.output_dir` you choose. Only open project files you trust.

## Reporting a vulnerability

Please do **not** open a public issue. Use GitHub's private vulnerability reporting
(*Security → Report a vulnerability* on the repository page). You will get an answer as soon as possible.
