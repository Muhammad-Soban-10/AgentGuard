# Deployment

Development uses root `docker-compose.yml`.

Production-style deployment keeps independent roles:
- frontend
- API
- gateway
- worker(s)
- PostgreSQL
- Redis
- S3-compatible evidence storage
- approved OIDC provider

Do not bake secrets into images.
Gateway/policy/action credentials must be runtime supplied and least privilege.
