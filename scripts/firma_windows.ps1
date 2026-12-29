param(
    [ValidateSet('Detectar','Firmar','Verificar')]
    [string]$Accion = 'Detectar',
    [string]$Huella = $env:MINISUPER_CERT_SHA1,
    [string]$Archivo
)

$ErrorActionPreference = 'Stop'
trap {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
}
# El proceso de Python puede heredar PSModulePath de otra edición de PowerShell.
Import-Module "$PSHOME\Modules\Microsoft.PowerShell.Security\Microsoft.PowerShell.Security.psd1"
$Huella = ($Huella -replace '\s', '').ToUpperInvariant()
if (($Huella -or $Accion -ne 'Detectar') -and $Huella -notmatch '^[0-9A-F]{40}$') {
    throw 'Indica los 40 caracteres de la huella del certificado en MINISUPER_CERT_SHA1.'
}

$kits = Join-Path ${env:ProgramFiles(x86)} 'Windows Kits\10\bin'
$tool = Get-ChildItem -Path "$kits\*\x64\signtool.exe" -File -ErrorAction SilentlyContinue |
    Where-Object { $_.Directory.Parent.Name -match '^\d+(\.\d+){1,3}$' } |
    Sort-Object { [version]$_.Directory.Parent.Name } -Descending |
    Select-Object -First 1 -ExpandProperty FullName
if (-not $tool) { throw 'Instala las herramientas de firma del SDK de Windows.' }

if ($Accion -ne 'Verificar') {
    $ahora = Get-Date
    $validos = @{}
    foreach ($almacen in 'LocalMachine','CurrentUser') {
        foreach ($cert in Get-ChildItem -Path "Cert:\$almacen\My") {
            if ($cert.EnhancedKeyUsageList.ObjectId -notcontains '1.3.6.1.5.5.7.3.3') { continue }
            if ($Huella -and $cert.Thumbprint -ne $Huella) { continue }
            if (-not $cert.HasPrivateKey -or $cert.Issuer -eq $cert.Subject -or
                $cert.NotBefore -gt $ahora -or $cert.NotAfter -le $ahora) { continue }
            if ($cert.Verify()) { $validos[$cert.Thumbprint] = $almacen }
        }
    }
    if ($validos.Count -eq 0) {
        throw 'No hay certificado de firma de código válido. Conecta el dispositivo del proveedor y comprueba la cadena de confianza y la huella. Se excluyen los autofirmados.'
    }
    if ($validos.Count -gt 1) {
        throw 'Hay varios certificados. Selecciona uno mediante MINISUPER_CERT_SHA1.'
    }
    $Huella = @($validos.Keys)[0]
    if ($Accion -eq 'Detectar') {
        Write-Output $Huella
        exit 0
    }
    $opciones = @('sign', '/sha1', $Huella, '/s', 'My', '/fd', 'SHA256',
                  '/tr', 'http://timestamp.digicert.com', '/td', 'SHA256')
    if ($validos[$Huella] -eq 'LocalMachine') { $opciones += '/sm' }
    & $tool @opciones $Archivo
    if ($LASTEXITCODE -ne 0) { throw "Falló la firma o el sello de tiempo de $Archivo" }
}

& $tool verify /pa /tw $Archivo
if ($LASTEXITCODE -ne 0) { throw "Windows no pudo verificar $Archivo" }
$firma = Get-AuthenticodeSignature -LiteralPath $Archivo
if ($firma.Status -ne 'Valid' -or $firma.SignerCertificate.Thumbprint -ne $Huella -or
    -not $firma.TimeStamperCertificate) {
    throw "Firma, editor o sello de tiempo incorrectos en $Archivo"
}
