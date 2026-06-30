# 2nd Brain Data Gateway launcher.
# Starts the REST API (if not already up) on 127.0.0.1:8077, then opens the dashboard.
# ponytail: interpreter path hard-coded to this box's 64-bit Python (real embeddings).
#           Move it / reinstall Python -> update $py below.

$py  = 'C:\Users\René\AppData\Local\Programs\Python\Python311\python.exe'
$dir = 'F:\Coding\2nd Brain Brain\Things\vault-api'
$url = 'http://127.0.0.1:8077/dashboard'

function Port-Up {
    try {
        $c = New-Object Net.Sockets.TcpClient
        $c.Connect('127.0.0.1', 8077)
        $c.Close()
        return $true
    } catch { return $false }
}

if (-not (Port-Up)) {
    if (-not (Test-Path $py)) {
        # 64-bit interpreter missing: fall back to whatever 'python' is on PATH
        # (hashing embeddings instead of the real model, but it still runs).
        $py = 'python'
    }
    Start-Process -FilePath $py -ArgumentList 'rest_api.py' -WorkingDirectory $dir -WindowStyle Hidden
    # wait up to 30s for the port to accept
    for ($i = 0; $i -lt 60 -and -not (Port-Up); $i++) { Start-Sleep -Milliseconds 500 }
}

Start-Process $url
