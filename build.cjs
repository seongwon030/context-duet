// Standalone validators keep working after npx evicts its cache.
const {buildSync} = require('esbuild');
buildSync({entryPoints:['relay/scripts/structured.cjs','relay/scripts/webcheck.cjs','relay/scripts/project_validate.cjs'],
  platform:'node',target:'node18',bundle:true,format:'cjs',outExtension:{'.js':'.cjs'},
  outdir:'relay/bundle/scripts',legalComments:'inline',minify:true});
