<?php
/*
 * yt.php — proxy pentru Visualizer Studio (alternativă la Cloudflare Worker), pentru orice hosting cu PHP + cURL.
 * Urcă fișierul pe hosting (ex. public_html/yt.php) și pune adresa lui în aplicație la „Proxy YouTube”:
 *   https://domeniul-tau.ro/yt.php
 *
 *   yt.php?ytaudio=ID  -> sunetul videoclipului (aplicația îl redă ca pe un MP3, fără partajarea tabului)
 *   yt.php?yt=ID       -> subtitrările videoclipului (versuri cu timpi exacți)
 *   yt.php?url=...     -> doar pentru traducerea versurilor (translate.googleapis.com)
 */

$ALLOWED_ORIGINS = ['https://v3ng3ance.github.io', 'http://localhost', 'http://127.0.0.1', 'null'];

@set_time_limit(0);
@ini_set('zlib.output_compression', '0');
while (ob_get_level()) ob_end_clean();

$origin = $_SERVER['HTTP_ORIGIN'] ?? '';
$okOrigin = $origin === '' || in_array($origin, $ALLOWED_ORIGINS, true) || preg_match('#^http://(localhost|127\.0\.0\.1)(:\d+)?$#', $origin);
if (!$okOrigin) { http_response_code(403); exit('Origine nepermisă'); }
header('Access-Control-Allow-Origin: ' . ($origin ?: '*'));
header('Vary: Origin');
header('Access-Control-Allow-Headers: Range');
header('Access-Control-Expose-Headers: Content-Length, Content-Range, Content-Type, X-Title, X-Author, X-Length');
if (($_SERVER['REQUEST_METHOD'] ?? 'GET') === 'OPTIONS') exit;

const UA_WEB = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36';
$CLIENTS = [
  ['name' => 'ANDROID_VR', 'id' => 28, 'version' => '1.65.10',
   'ua' => 'com.google.android.apps.youtube.vr.oculus/1.65.10 (Linux; U; Android 12L; eureka-user Build/SQ3A.220605.009.A1) gzip',
   'extra' => ['androidSdkVersion' => 32, 'osName' => 'Android', 'osVersion' => '12L', 'deviceMake' => 'Oculus', 'deviceModel' => 'Quest 3']],
  ['name' => 'IOS', 'id' => 5, 'version' => '20.10.4',
   'ua' => 'com.google.ios.youtube/20.10.4 (iPhone16,2; U; CPU iOS 18_3_2 like Mac OS X;)',
   'extra' => ['deviceMake' => 'Apple', 'deviceModel' => 'iPhone16,2', 'osName' => 'iPhone', 'osVersion' => '18.3.2.22D82']],
  ['name' => 'TVHTML5', 'id' => 7, 'version' => '7.20250312.16.00', 'ua' => 'Mozilla/5.0 (ChromiumStylePlatform) Cobalt/Version', 'extra' => []],
  ['name' => 'WEB', 'id' => 1, 'version' => '2.20250312.04.00', 'ua' => UA_WEB, 'extra' => []],
];

function out_json($o, $st = 200) {
  http_response_code($st);
  header('Content-Type: application/json; charset=utf-8');
  header('Cache-Control: ' . ($st === 200 ? 'public, max-age=3600' : 'no-store'));
  echo json_encode($o, JSON_UNESCAPED_UNICODE);
  exit;
}

function http_get($url, $ua, $headers = []) {
  $ch = curl_init($url);
  curl_setopt_array($ch, [CURLOPT_RETURNTRANSFER => true, CURLOPT_FOLLOWLOCATION => true, CURLOPT_TIMEOUT => 30,
    CURLOPT_USERAGENT => $ua, CURLOPT_HTTPHEADER => $headers, CURLOPT_ENCODING => '']);
  $body = curl_exec($ch);
  $code = curl_getinfo($ch, CURLINFO_RESPONSE_CODE);
  curl_close($ch);
  return [$code, $body === false ? '' : $body];
}

function yt_player($id, $c) {
  $payload = json_encode([
    'context' => ['client' => array_merge(['clientName' => $c['name'], 'clientVersion' => $c['version'], 'hl' => 'en', 'gl' => 'US'], $c['extra'])],
    'videoId' => $id, 'contentCheckOk' => true, 'racyCheckOk' => true,
  ]);
  $ch = curl_init('https://www.youtube.com/youtubei/v1/player?prettyPrint=false');
  curl_setopt_array($ch, [CURLOPT_RETURNTRANSFER => true, CURLOPT_POST => true, CURLOPT_POSTFIELDS => $payload, CURLOPT_TIMEOUT => 20,
    CURLOPT_USERAGENT => $c['ua'], CURLOPT_ENCODING => '',
    CURLOPT_HTTPHEADER => ['Content-Type: application/json', 'Origin: https://www.youtube.com', 'X-YouTube-Client-Name: ' . $c['id'],
      'X-YouTube-Client-Version: ' . $c['version'], 'Cookie: SOCS=CAI; CONSENT=YES+']]);
  $r = curl_exec($ch);
  curl_close($ch);
  return json_decode($r ?: '{}', true) ?: [];
}

function lang_score($code, $pref) {
  foreach ($pref as $i => $p) if ($code === $p || explode('-', $code)[0] === $p) return $i;
  return 99;
}

/* ---------- subtitrări ---------- */
if (isset($_GET['yt'])) {
  $id = $_GET['yt'];
  if (!preg_match('/^[\w-]{11}$/', $id)) out_json(['error' => 'ID video invalid'], 400);
  $pref = array_values(array_filter([$_GET['lang'] ?? null, 'ro', 'en']));
  $tried = [];
  foreach ($CLIENTS as $c) {
    $j = yt_player($id, $c);
    $tracks = $j['captions']['playerCaptionsTracklistRenderer']['captionTracks'] ?? [];
    $tried[] = $c['name'] . ': ' . ($j['playabilityStatus']['status'] ?? '?') . ', ' . count($tracks) . ' subtitrări';
    if (!$tracks) continue;
    $manual = array_values(array_filter($tracks, fn($t) => ($t['kind'] ?? '') !== 'asr'));
    $asr = array_values(array_filter($tracks, fn($t) => ($t['kind'] ?? '') === 'asr'));
    usort($manual, fn($a, $b) => lang_score($a['languageCode'], $pref) <=> lang_score($b['languageCode'], $pref));
    foreach (array_merge($manual, $asr) as $t) {
      $u = $t['baseUrl'];
      if (strpos($u, 'http') !== 0) $u = 'https://www.youtube.com' . $u;
      $u .= (strpos($u, '?') === false ? '?' : '&') . 'fmt=json3';
      [$code, $txt] = http_get($u, $c['ua'], ['Cookie: SOCS=CAI']);
      if ($code === 200 && strpos($txt, '"events"') !== false) {
        out_json(['lang' => $t['languageCode'], 'auto' => ($t['kind'] ?? '') === 'asr', 'client' => $c['name'],
          'name' => $t['name']['simpleText'] ?? ($t['name']['runs'][0]['text'] ?? $t['languageCode']),
          'title' => $j['videoDetails']['title'] ?? '', 'author' => $j['videoDetails']['author'] ?? '',
          'length' => (int)($j['videoDetails']['lengthSeconds'] ?? 0), 'data' => json_decode($txt, true)]);
      }
      $tried[] = $c['name'] . ' ' . $t['languageCode'] . ': ' . $code;
    }
  }
  out_json(['error' => 'YouTube nu a dat subtitrările pentru acest videoclip', 'tried' => $tried], 404);
}

/* ---------- sunet ---------- */
if (isset($_GET['ytaudio'])) {
  $id = $_GET['ytaudio'];
  if (!preg_match('/^[\w-]{11}$/', $id)) out_json(['error' => 'ID video invalid'], 400);
  $tried = [];
  foreach ($CLIENTS as $c) {
    if ($c['name'] === 'WEB') continue;
    $j = yt_player($id, $c);
    $fmts = array_values(array_filter($j['streamingData']['adaptiveFormats'] ?? [],
      fn($f) => !empty($f['url']) && strpos($f['mimeType'] ?? '', 'audio/') === 0));
    $tried[] = $c['name'] . ': ' . ($j['playabilityStatus']['status'] ?? '?') . ', ' . count($fmts) . ' formate audio';
    if (!$fmts) continue;
    usort($fmts, function ($a, $b) {
      if (($a['itag'] ?? 0) == 140) return -1;
      if (($b['itag'] ?? 0) == 140) return 1;
      return ($b['bitrate'] ?? 0) <=> ($a['bitrate'] ?? 0);
    });
    foreach (array_slice($fmts, 0, 3) as $f) {
      $type = explode(';', $f['mimeType'] ?? 'audio/mp4')[0];
      $status = 0; $sent = false;
      $hdr = [];
      if (!empty($_SERVER['HTTP_RANGE'])) $hdr[] = 'Range: ' . $_SERVER['HTTP_RANGE'];
      $ch = curl_init($f['url']);
      curl_setopt_array($ch, [CURLOPT_FOLLOWLOCATION => true, CURLOPT_USERAGENT => $c['ua'], CURLOPT_HTTPHEADER => $hdr,
        CURLOPT_CONNECTTIMEOUT => 15, CURLOPT_TIMEOUT => 0,
        CURLOPT_HEADERFUNCTION => function ($ch, $line) use (&$status) {
          if (preg_match('#^HTTP/\S+\s+(\d+)#', $line, $m)) $status = (int)$m[1];
          elseif ($status === 200 || $status === 206) {
            if (preg_match('/^(content-length|content-range):/i', $line)) header(trim($line));
          }
          return strlen($line);
        },
        CURLOPT_WRITEFUNCTION => function ($ch, $data) use (&$status, &$sent, $type, $j) {
          if ($status !== 200 && $status !== 206) return strlen($data); // ignorăm corpul erorilor
          if (!$sent) {
            $sent = true;
            http_response_code($status);
            header('Content-Type: ' . $type);
            header('Accept-Ranges: bytes');
            header('Cache-Control: no-store');
            header('X-Accel-Buffering: no');
            header('X-Title: ' . rawurlencode($j['videoDetails']['title'] ?? ''));
            header('X-Author: ' . rawurlencode($j['videoDetails']['author'] ?? ''));
            header('X-Length: ' . ($j['videoDetails']['lengthSeconds'] ?? ''));
          }
          echo $data; flush();
          return strlen($data);
        }]);
      curl_exec($ch);
      curl_close($ch);
      if ($sent) exit;
      $tried[] = $c['name'] . ' itag ' . ($f['itag'] ?? '?') . ': ' . $status;
    }
  }
  out_json(['error' => 'YouTube nu a dat sunetul pentru acest videoclip', 'tried' => $tried], 404);
}

/* ---------- traducere versuri ---------- */
if (isset($_GET['url'])) {
  $u = $_GET['url'];
  if (strpos($u, 'https://translate.googleapis.com/') !== 0) out_json(['error' => 'URL nepermis'], 400);
  [$code, $body] = http_get($u, UA_WEB);
  http_response_code($code ?: 502);
  header('Content-Type: application/json; charset=utf-8');
  echo $body;
  exit;
}

header('Content-Type: text/plain; charset=utf-8');
echo 'Proxy YouTube Visualizer Studio funcționează';
