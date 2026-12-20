$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$env:PYTHONPATH = "$PSScriptRoot\.deps"
$protected = Get-Content .env.hook | ConvertTo-SecureString
$env:RELAY_SIGNING_KEY = [System.Net.NetworkCredential]::new('', $protected).Password
try {
    python -c "import app, os; app.HOOK=os.environ.pop('RELAY_SIGNING_KEY'); assert app.HOOK; app.DB=os.path.join(os.getenv('RELAY_DATA_DIR','.'),'test-mode.db'); app.serve(None,5061)"
} finally {
    Remove-Item Env:RELAY_SIGNING_KEY
}
