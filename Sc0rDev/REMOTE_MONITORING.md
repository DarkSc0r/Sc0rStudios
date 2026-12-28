# Sc0rDev private monitoring

The dashboard listens only on 127.0.0.1. The monitored application, Git and Ollama have no remote route. Sc0rDev checks the original HTTPS tailnet hostname and exact owner identity supplied by Tailscale Serve. Direct loopback remains read-only. No task prompt, output, source path, diff or account credential is included in the status API. Status collection uses local files and Ollama's GET process-status endpoint, without inference.

## Private setup

Install Tailscale on the Windows PC and phone, then sign in to the same tailnet. Use MagicDNS and enable tailnet HTTPS certificates if requested. Configure the following in the ignored sc0rdev.local.json file using your actual tailnet HTTPS hostname and your owner login:

~~~json
"monitor_remote": {
  "host": "workstation.example-tailnet.ts.net",
  "owner_login": "owner@example.invalid"
}
~~~

From the Sc0rDev directory, start the default read-only dashboard:

~~~powershell
..\.venv\Scripts\python.exe -m sc0rdev --config sc0rdev.local.json dashboard
~~~

Configure Tailscale Serve to proxy only http://127.0.0.1:8766. Use only Tailscale Serve. Do not forward the Studio or Ollama ports. Check the current Serve configuration before adding a listener. On the phone, disable Wi-Fi and open the HTTPS hostname with Tailscale connected. Confirm the connection indicator and queue, then disconnect Tailscale and verify that the private address cannot be reached.

## Separate pause and resume mode

The optional dashboard flag --remote-controls adds two actions. Only the configured authenticated private identity, from the same HTTPS origin, can submit either action. Sc0rDev applies them at an idle queue boundary and rejects them while a task holds the queue lock. It exposes no approval, execution, release, or repository mutation API. Leave this flag off for read-only monitoring.

## Optional Discord summaries

Set SC0RDEV_DISCORD_WEBHOOK in the private environment where you start Sc0rDev, then run:

~~~powershell
..\.venv\Scripts\python.exe -m sc0rdev discord-notify --watch
~~~

The first pass records existing outcomes without sending them. Later messages contain counts of completed, failed or blocked work. They include no task identities, credentials, notes, diffs or file paths. The webhook uses only Discord's HTTPS endpoint and is never saved or written to a log. This notifier can be stopped separately from the dashboard and watcher.
