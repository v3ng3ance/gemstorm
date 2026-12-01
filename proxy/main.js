// Proxy pentru Visualizer Studio și TV România Live — rulează pe Deno Deploy (gratuit, login cu GitHub).
// Folosește exact același cod ca worker.js (varianta Cloudflare).
import worker from "./worker.js";

Deno.serve((req) => worker.fetch(req));
