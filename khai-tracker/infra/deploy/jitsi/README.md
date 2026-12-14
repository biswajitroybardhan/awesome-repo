# Jitsi teleconsult deployment (scaffold)

Placeholder for a self-hosted Jitsi stack used by the teleconsult feature.

Nothing is deployed yet. When implementing:

- Terminate TLS at the reverse proxy.
- Enable JWT authentication and room-level access control.
- Do not record consultations unless the patient explicitly consents.
- Keep the video stack on a separate host/network from patient data stores.

A minimal upstream reference is the official `jitsi/docker-jitsi-meet`
repository. Pin image tags and review the security guide before exposing it.
