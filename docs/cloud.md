# Stable webhook hosting on a Linux VM

This deployment replaces a temporary tunnel. It requires a persistent Docker host with Compose v2, a domain you control and inbound TCP 80/443. The server and DNS are external resources; checking in configuration does not provision them. Use one host and one persistent volume. Do not run the merchant application locally against a different database.

1. Point a DNS A record such as hooks.example.com at the VM's public address. Publish AAAA only if IPv6 reaches the same host. Allow SSH only for administrators. Do not open 5080 or 5061 in the cloud firewall.
2. Clone the repository on the VM. Follow [secret file setup](deployment.md#start-a-stable-sandbox). Store secrets outside Git. Use only Razorpay Test Mode credentials and a separate signing secret.
3. In the repository root run:

~~~sh
export RELAY_DOMAIN=hooks.example.com
export RELAY_SECRETS_DIR=/srv/relay-secrets
docker compose -f compose.yaml -f compose.cloud.yaml up -d --build --wait
docker compose -f compose.yaml -f compose.cloud.yaml ps
curl -i -X POST "https://$RELAY_DOMAIN/webhook" -d '{}'
curl -i "https://$RELAY_DOMAIN/metrics"
~~~

Replace the example hostname first. Caddy obtains TLS certificates and forwards only POST /webhook. Wait for HTTP 401 with Invalid signature on the first probe and 404 on the second. A 502 is not a successful test. Inspect edge logs if TLS issuance or routing fails.

4. From your laptop, forward the private merchant port with **ssh -N -L 5080:127.0.0.1:5080 user@host**. Stop any local checkout occupying 5080 first. Open http://127.0.0.1:5080/ through this forward. The webhook stays reachable when you close SSH.
5. Change the Razorpay Test Mode URL only after the probes pass. Use the configured signing secret, payment.captured and payment.failed. Create fresh test orders on this deployment. Check the event IDs in the order view before reconciliation.

For upgrades preserve both the orders and certificates volumes. Back up SQLite before replacing the service. Never run compose down with the volumes flag during routine maintenance. To roll back, redeploy a compatible release and check both probes. If moving back to a tunnel, switch Razorpay to the matching listener and database first.
