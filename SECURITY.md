# Security Policy

## Supported Versions

Only the latest released version of this integration is supported with fixes, including security fixes. Please update to the latest release before reporting an issue.

## Reporting a Vulnerability

If you discover a security vulnerability in this project, please **do not** open a public issue. Instead, use GitHub's private reporting feature:

[Report a vulnerability](https://github.com/Videobarista/softron-ontheair-video-ha/security/advisories/new)

This is a hobby project maintained in spare time, not a commercial product with a dedicated security team. You should get an acknowledgement within a few days; please allow time for a fix to be developed and tested, especially for anything that needs a running OnTheAir Video instance to verify.

## Scope

This integration communicates with OnTheAir Video over a local network connection: its REST API over HTTP or HTTPS (port 8081 for the first instance, 8082 for the second, and so on) and the WebSocket on that same port. It does not send data anywhere else. As with any local-network integration, only expose the playout Mac and your Home Assistant instance on networks you trust.
