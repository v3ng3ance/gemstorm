# Proxy Visualizer Studio

Același cod (`worker.js`) merge pe două platforme, ambele conectate direct la acest repo GitHub.

## Cloudflare Workers (recomandat, permanent)
1. dash.cloudflare.com → Workers & Pages → Create → Import a repository.
2. Conectează GitHub și alege `v3ng3ance/gemstorm`.
3. Root directory: `proxy` (folosește `wrangler.toml` din folder). Deploy.
4. Copiază adresa `…workers.dev` în Visualizer Studio, la „Proxy YouTube”.

## Deno Deploy (temporar — se închide în 2027)
console.deno.com → aplicație nouă din `v3ng3ance/gemstorm`, director `proxy`, fișier `main.js`.

Rute: `?ytaudio=ID` (sunet), `?yt=ID` (subtitrări), `?url=...` (proxy TV / traducere).
