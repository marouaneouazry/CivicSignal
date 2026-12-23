function Write-NewLocalFile([string]$Path, [string]$Content) {
    $temporary = Join-Path $State ([guid]::NewGuid().ToString('N'))
    try {
        [IO.File]::WriteAllText($temporary, $Content)
        [IO.File]::Move($temporary, $Path)
    } finally {
        if (Test-Path -LiteralPath $temporary) { Remove-Item -LiteralPath $temporary }
    }
}

function Get-LocalKeyPath($Config, [string]$Name, [string]$Default, [switch]$Pem) {
    $value = $Config[$Name]
    if (-not $value) { return (Join-Path $State $Default) }
    if ($Pem) {
        $uri = $null
        if ($value -notlike 'file://*' -or -not [uri]::TryCreate($value, 'Absolute', [ref]$uri) -or
            -not $uri.IsFile -or $uri.IsUnc) {
            throw "Set $Name to a local file:/// URI."
        }
        $value = $uri.LocalPath
    }
    if (-not [IO.Path]::IsPathFullyQualified($value) -or $value.StartsWith('\\') -or
        -not (Test-Path -LiteralPath $value -PathType Leaf)) {
        throw "$Name must refer to an existing local key file. Correct the path or omit it to use a generated local key."
    }
    $value
}

function ConvertTo-Base64Url([byte[]]$Bytes) {
    [Convert]::ToBase64String($Bytes).TrimEnd('=').Replace('/', '_').Replace('+', '-')
}

function ConvertFrom-Base64Url([string]$Value) {
    $base64 = $Value.Replace('_', '/').Replace('-', '+')
    [Convert]::FromBase64String($base64.PadRight(4 * [int][Math]::Ceiling($base64.Length / 4), '='))
}

function Initialize-WorkloadKey($Config, [string]$Prefix, [string]$FileStem) {
    $privateName = "${prefix}_PRIVATE_JWK_FILE"
    $publicName = "${prefix}_PUBLIC_JWK_FILE"
    $privatePath = Get-LocalKeyPath $Config $privateName "$FileStem-private.jwk"
    $publicPath = Get-LocalKeyPath $Config $publicName "$FileStem-public.jwk"
    $rsa = [Security.Cryptography.RSA]::Create(3072)
    try {
        if (Test-Path -LiteralPath $privatePath) {
            Protect-LocalPath $privatePath
            try {
                $private = Get-Content -LiteralPath $privatePath -Raw | ConvertFrom-Json -AsHashtable
                if ($private.kty -cne 'RSA' -or -not $private.kid) { throw 'Missing RSA key or key ID.' }
                $parameters = [Security.Cryptography.RSAParameters]@{
                    Modulus = ConvertFrom-Base64Url $private.n
                    Exponent = ConvertFrom-Base64Url $private.e
                    D = ConvertFrom-Base64Url $private.d
                    P = ConvertFrom-Base64Url $private.p
                    Q = ConvertFrom-Base64Url $private.q
                    DP = ConvertFrom-Base64Url $private.dp
                    DQ = ConvertFrom-Base64Url $private.dq
                    InverseQ = ConvertFrom-Base64Url $private.qi
                }
                $rsa.ImportParameters($parameters)
                if ($rsa.KeySize -lt 2048) { throw 'RSA key is too short.' }
            } catch { throw "$privateName must contain a valid RSA private JWK (2048+ bits, with kid)." }
            $public = @{ kty = 'RSA'; kid = $private.kid; n = $private.n; e = $private.e }
        } else {
            if (Test-Path -LiteralPath $publicPath) { throw "Restore $privateName before retrying. The existing public key will be preserved." }
            $parameters = $rsa.ExportParameters($true)
            $public = @{ kty = 'RSA'; kid = [guid]::NewGuid().ToString('N')
                n = ConvertTo-Base64Url $parameters.Modulus; e = ConvertTo-Base64Url $parameters.Exponent }
            $private = $public + @{ d = ConvertTo-Base64Url $parameters.D
                p = ConvertTo-Base64Url $parameters.P; q = ConvertTo-Base64Url $parameters.Q
                dp = ConvertTo-Base64Url $parameters.DP; dq = ConvertTo-Base64Url $parameters.DQ
                qi = ConvertTo-Base64Url $parameters.InverseQ }
            Write-NewLocalFile $privatePath ($private | ConvertTo-Json)
            Protect-LocalPath $privatePath
        }
        if (Test-Path -LiteralPath $publicPath) {
            Assert-PlainPath $publicPath
            try {
                $existing = Get-Content -LiteralPath $publicPath -Raw | ConvertFrom-Json -AsHashtable
                foreach ($field in $public.Keys) {
                    if ($existing[$field] -cne $public[$field]) { throw 'Mismatch.' }
                }
                foreach ($field in @('d', 'p', 'q', 'dp', 'dq', 'qi', 'oth')) {
                    if ($existing.Contains($field)) { throw 'Private material in public file.' }
                }
            } catch { throw "$publicName must contain only public material and match $privateName and its kid." }
        } else {
            Write-NewLocalFile $publicPath ($public | ConvertTo-Json)
        }
        $Config[$privateName] = $privatePath
        $Config[$publicName] = $publicPath
        $public.n
    } finally {
        $rsa.Dispose()
    }
}

function Initialize-SigningKeys($Config) {
    $authPath = Get-LocalKeyPath $Config 'AUTH_JWT_PRIVATE_KEY_LOCATION' 'auth-private.pem' -Pem
    $auth = [Security.Cryptography.RSA]::Create(3072)
    try {
        if (Test-Path -LiteralPath $authPath) {
            Protect-LocalPath $authPath
            try {
                $pem = [IO.File]::ReadAllText($authPath)
                if ($pem -notmatch '-----BEGIN PRIVATE KEY-----') { throw 'Invalid PEM format.' }
                $auth.ImportFromPem($pem)
                if ($auth.KeySize -lt 2048) { throw 'RSA key is too short.' }
            } catch { throw 'AUTH_JWT_PRIVATE_KEY_LOCATION must point to an unencrypted PKCS#8 RSA private PEM (2048+ bits).' }
        } else {
            Write-NewLocalFile $authPath ($auth.ExportPkcs8PrivateKeyPem())
            Protect-LocalPath $authPath
        }
        $Config['AUTH_JWT_PRIVATE_KEY_LOCATION'] = ([uri]$authPath).AbsoluteUri
        $authModulus = ConvertTo-Base64Url ($auth.ExportParameters($false)).Modulus
    } finally {
        $auth.Dispose()
    }
    $workflowModulus = Initialize-WorkloadKey $Config 'WORKFLOW_DIRECTORY' 'workflow'
    $notificationModulus = Initialize-WorkloadKey $Config 'NOTIFICATION_DIRECTORY' 'notification'
    $eligibilityModulus = Initialize-WorkloadKey $Config 'AUTH_ELIGIBILITY' 'auth-eligibility'
    $aiWorkloadModulus = Initialize-WorkloadKey $Config 'AI_WORKLOAD' 'ai-workload'
    if ((@($authModulus, $workflowModulus, $notificationModulus, $eligibilityModulus, $aiWorkloadModulus) |
            Sort-Object -CaseSensitive -Unique).Count -ne 5) {
        throw 'Auth access tokens and each of the four workload keypairs must use distinct RSA signing identities.'
    }
}
