Set-Location $PSScriptRoot
$env:PYTHONPATH = "$PSScriptRoot\.deps"
python app.py
