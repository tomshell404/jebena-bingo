<?php
/**
 * Jebena Bingo — Ethiopian Receipt Verification Proxy API for Plesk Shared Hosting
 * Upload this file to httpdocs/verify_receipt.php on your Plesk domain (e.g. tibebstack.com.et).
 * Then set "Ethiopian Receipt Relay URL" in Jebena Bingo Admin Settings to:
 *   https://tibebstack.com.et/verify_receipt.php
 * and set "Receipt Relay Secret" to match $RELAY_SECRET below.
 */

// 1. Set a strong secret key and enter the same key in Admin -> Settings -> Receipt Relay Secret
$RELAY_SECRET = 'habesha_admin_2025';

// Allow only official TeleBirr & CBE Birr receipt hosts (SSRF protection)
$ALLOWED_HOSTS = [
    'transactioninfo.ethiotelecom.et',
    'cbepay1.cbe.com.et',
];

// Health check endpoint: GET /verify_receipt.php?health=1
if (isset($_GET['health'])) {
    header('Content-Type: application/json; charset=utf-8');
    echo json_encode(['ok' => true, 'service' => 'jebena-receipt-api']);
    exit;
}

// Verify shared secret
$providedSecret = $_SERVER['HTTP_X_RELAY_SECRET'] ?? ($_GET['secret'] ?? '');
if ($RELAY_SECRET !== '' && !hash_equals($RELAY_SECRET, (string)$providedSecret)) {
    http_response_code(403);
    header('Content-Type: application/json; charset=utf-8');
    echo json_encode(['ok' => false, 'error' => 'Invalid relay secret']);
    exit;
}

$targetUrl = trim((string)($_GET['url'] ?? ''));
if ($targetUrl === '') {
    http_response_code(400);
    header('Content-Type: application/json; charset=utf-8');
    echo json_encode(['ok' => false, 'error' => 'Missing url parameter']);
    exit;
}

$parts = parse_url($targetUrl);
$scheme = strtolower($parts['scheme'] ?? '');
$host = strtolower($parts['host'] ?? '');
if (strpos($host, 'www.') === 0) {
    $host = substr($host, 4);
}

if (!in_array($scheme, ['http', 'https'], true) || !in_array($host, $ALLOWED_HOSTS, true)) {
    http_response_code(400);
    header('Content-Type: application/json; charset=utf-8');
    echo json_encode(['ok' => false, 'error' => 'URL host not in allowlist']);
    exit;
}

function fetch_with_curl($targetUrl, $verifySsl = true) {
    $ch = curl_init($targetUrl);
    curl_setopt_array($ch, [
        CURLOPT_RETURNTRANSFER => true,
        CURLOPT_FOLLOWLOCATION => true,
        CURLOPT_MAXREDIRS => 5,
        CURLOPT_CONNECTTIMEOUT => 12,
        CURLOPT_TIMEOUT => 25,
        CURLOPT_IPRESOLVE => CURL_IPRESOLVE_V4,
        CURLOPT_ENCODING => '',
        CURLOPT_COOKIEFILE => '',
        CURLOPT_HTTP_VERSION => CURL_HTTP_VERSION_1_1,
        CURLOPT_SSL_VERIFYPEER => $verifySsl,
        CURLOPT_SSL_VERIFYHOST => $verifySsl ? 2 : 0,
        CURLOPT_USERAGENT => 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
        CURLOPT_HTTPHEADER => [
            'Accept: text/html,application/xhtml+xml,application/pdf,*/*;q=0.9',
            'Accept-Language: en-US,en;q=0.9',
            'Connection: close',
        ],
    ]);
    $body = curl_exec($ch);
    $httpCode = (int)curl_getinfo($ch, CURLINFO_HTTP_CODE);
    $contentType = (string)curl_getinfo($ch, CURLINFO_CONTENT_TYPE);
    $curlErr = curl_error($ch);
    curl_close($ch);
    return [$body, $httpCode, $contentType, $curlErr];
}

list($body, $httpCode, $contentType, $curlErr) = fetch_with_curl($targetUrl, true);
if ($body === false || $httpCode === 0) {
    // Retry without strict SSL verification (CBE Birr / local portals often have incomplete CA chains)
    list($body2, $httpCode2, $contentType2, $curlErr2) = fetch_with_curl($targetUrl, false);
    if ($body2 !== false && $httpCode2 > 0) {
        $body = $body2;
        $httpCode = $httpCode2;
        $contentType = $contentType2;
        $curlErr = $curlErr2;
    } elseif ($curlErr2 !== '') {
        $curlErr = $curlErr2;
    }
}

// Fallback to PHP stream context if cURL timed out / failed to connect
if (($body === false || $httpCode === 0) && ini_get('allow_url_fopen')) {
    $ctx = stream_context_create([
        'http' => [
            'method' => 'GET',
            'timeout' => 20,
            'ignore_errors' => true,
            'header' => "User-Agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36\r\nAccept: text/html,application/pdf,*/*\r\nConnection: close\r\n",
        ],
        'ssl' => [
            'verify_peer' => false,
            'verify_peer_name' => false,
        ],
    ]);
    $streamBody = @file_get_contents($targetUrl, false, $ctx);
    if ($streamBody !== false && strlen($streamBody) > 0) {
        $body = $streamBody;
        $httpCode = 200;
        if (isset($http_response_header) && is_array($http_response_header)) {
            foreach ($http_response_header as $hdr) {
                if (preg_match('/^HTTP\/\S+\s+(\d+)/i', $hdr, $m)) {
                    $httpCode = (int)$m[1];
                } elseif (stripos($hdr, 'Content-Type:') === 0) {
                    $contentType = trim(substr($hdr, 13));
                }
            }
        }
    }
}

if ($body === false || $httpCode !== 200 || strlen($body) === 0) {
    http_response_code($httpCode >= 400 ? $httpCode : 502);
    header('Content-Type: application/json; charset=utf-8');
    echo json_encode([
        'ok' => false,
        'upstream_status' => $httpCode,
        'error' => $curlErr ?: 'Upstream receipt fetch failed',
    ]);
    exit;
}

if (substr($body, 0, 4) === '%PDF' || stripos($contentType, 'pdf') !== false) {
    header('Content-Type: application/pdf');
} else {
    header('Content-Type: text/html; charset=utf-8');
}
echo $body;
