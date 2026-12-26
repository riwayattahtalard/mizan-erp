/**
 * Génère les assets (icône, splash, adaptive-icon, favicon) d'une app Mizan.
 *
 * Usage :  node scripts/generate-assets.js <agent|admin>
 * ou :     npm run assets:agent   /   npm run assets:admin
 *
 * Les deux applications partagent **la même marque** — la balance Mizan, reprise
 * à l'identique de brand/mizan-mark.svg (et donc du site et du frontend). Seule
 * la couleur de la tuile change, pour qu'un téléphone qui a les deux
 * applications les distingue d'un coup d'œil sans casser la famille visuelle.
 */
const sharp = require('sharp')
const path = require('path')

const APPS = {
  // Direction : la tuile officielle, bleu nuit.
  admin: { tile: '#0B1220', label: 'Mizan Direction' },
  // Terrain : même marque, tuile sarcelle.
  agent: { tile: '#0D5C56', label: 'Mizan Terrain' },
}

const app = process.argv[2]
if (!APPS[app]) {
  console.error('Usage : node scripts/generate-assets.js <agent|admin>')
  process.exit(1)
}
const { tile, label } = APPS[app]
const OUT = path.join(__dirname, '..', 'apps', app, 'assets')

/**
 * Marque Mizan sur un canvas carré.
 * Géométrie identique à brand/mizan-mark.svg (viewBox 64×64), mise à l'échelle.
 *
 * @param scale  taille de la tuile rapportée au canvas (1 = pleine largeur)
 * @param tileOn dessine la tuile ; false = marque seule sur fond transparent
 */
function mark({ size, bg, scale = 1, tileOn = true }) {
  const s = size * scale
  const off = (size - s) / 2
  const u = s / 64 // 1 unité du dessin d'origine
  const x = (n) => off + n * u

  const tileRect = tileOn
    ? `<rect x="${off}" y="${off}" width="${s}" height="${s}" rx="${16 * u}" fill="${tile}"/>`
    : ''

  return Buffer.from(
    `<svg width="${size}" height="${size}" viewBox="0 0 ${size} ${size}" xmlns="http://www.w3.org/2000/svg">` +
      `<defs><linearGradient id="g" x1="${x(8)}" y1="${x(8)}" x2="${x(56)}" y2="${x(56)}" ` +
      `gradientUnits="userSpaceOnUse">` +
      `<stop offset="0%" stop-color="#5EEAD4"/>` +
      `<stop offset="55%" stop-color="#14B8A6"/>` +
      `<stop offset="100%" stop-color="#FFC94A"/>` +
      `</linearGradient></defs>` +
      (bg ? `<rect width="${size}" height="${size}" fill="${bg}"/>` : '') +
      tileRect +
      `<g fill="none" stroke="url(#g)" stroke-width="${3.4 * u}" stroke-linecap="round">` +
      `<path d="M${x(32)} ${x(19)}V${x(42)}"/>` +
      `<path d="M${x(23)} ${x(49)}H${x(41)}"/>` +
      `<path d="M${x(14)} ${x(37.2)} ${x(50)} ${x(26.8)}"/>` +
      `</g>` +
      `<circle cx="${x(14)}" cy="${x(37.2)}" r="${5.2 * u}" fill="#2DD4BF"/>` +
      `<circle cx="${x(50)}" cy="${x(26.8)}" r="${5.2 * u}" fill="#FFC94A"/>` +
      `<circle cx="${x(32)}" cy="${x(18.4)}" r="${3.6 * u}" fill="#F4F8FD"/>` +
      `</svg>`
  )
}

async function render(svg, size, file) {
  await sharp(svg, { density: 384 }).resize(size, size).png().toFile(path.join(OUT, file))
  console.log('✓', file, `(${size}×${size})`)
}

;(async () => {
  // Icône : tuile pleine, bord à bord (Android/iOS arrondissent eux-mêmes).
  await render(mark({ size: 1024, scale: 1 }), 1024, 'icon.png')

  // Splash : marque centrée sur fond plein — doit correspondre au
  // backgroundColor de app.json, sinon un liseré apparaît au lancement.
  await render(mark({ size: 1024, bg: tile, scale: 0.42, tileOn: false }), 1024, 'splash.png')

  // Adaptive icon (Android) : la zone sûre ne fait que ~66 % du canvas, d'où
  // une tuile réduite — sinon le masque système rogne la balance.
  await render(mark({ size: 1024, scale: 0.62 }), 1024, 'adaptive-icon.png')

  // Marque affichée dans l'app (écran de connexion), fond transparent.
  await render(mark({ size: 512, scale: 1 }), 512, 'mark.png')

  await render(mark({ size: 64, scale: 1 }), 64, 'favicon.png')

  console.log(`\nAssets « ${label} » générés dans`, OUT)
})()
