# Expose only the signed webhook listener. Leave this terminal running.
Set-Location $PSScriptRoot
if (-not (Test-Path .deps)) { New-Item -ItemType Directory .deps | Out-Null }
Write-Host 'Use the HTTPS address below plus /webhook in Razorpay Test Mode.'
ssh.exe -T -o BatchMode=yes -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile=.deps/relay_hosts -o ServerAliveInterval=20 -o ExitOnForwardFailure=yes -o IdentitiesOnly=yes -o IdentityFile=none -R 80:127.0.0.1:5061 nokey@localhost.run
