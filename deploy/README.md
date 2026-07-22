# InterviewOS deployment

This deployment runs InterviewOS, Hermes Agent, and Caddy on one Docker network.
Only Caddy publishes host ports; the Hermes API stays private.

## Server prerequisites

- A Linux VPS with Docker Engine and the Compose plugin
- At least 2 CPU cores, 4 GB RAM, and 20 GB disk recommended
- A domain with an A/AAAA record pointing to the server
- TCP ports 80 and 443 open

## Configure

```bash
cp deploy/.env.example deploy/.env.production
openssl rand -hex 32
```

Put the generated value in `HERMES_API_KEY`, then set the domain and demo login
in `deploy/.env.production`. Do not commit that file.

## Initialize Hermes once

Run the official interactive setup against the same persistent volume used by
the gateway:

```bash
docker compose --env-file deploy/.env.production -f deploy/compose.yaml \
  run --rm hermes setup
```

Choose and verify the model/provider during the wizard. After setup, confirm
that the delegation toolset is enabled.

## Start

```bash
docker compose --env-file deploy/.env.production -f deploy/compose.yaml \
  up -d --build
docker compose --env-file deploy/.env.production -f deploy/compose.yaml ps
```

Caddy obtains and renews HTTPS certificates automatically after DNS points to
the server. Open `https://<DOMAIN>` and sign in with the demo credentials.

## Inspect and update

```bash
docker compose --env-file deploy/.env.production -f deploy/compose.yaml logs -f
git pull
docker compose --env-file deploy/.env.production -f deploy/compose.yaml \
  pull
docker compose --env-file deploy/.env.production -f deploy/compose.yaml \
  up -d --build
```

Hermes sessions and configuration live in the `hermes-data` named volume and
survive container recreation. Never expose port 8642 publicly: Hermes has
powerful tools, including terminal and file access.
