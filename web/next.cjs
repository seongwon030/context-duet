module.exports = function withContextDuet(nextConfig = {}, { repoRoot = '.' } = {}) {
  // Keep Next's default production bundler and config untouched.
  if (process.env.NODE_ENV === 'production') return nextConfig
  return {
    ...nextConfig,
    webpack(config, context) {
      if (nextConfig.webpack) config = nextConfig.webpack(config, context)
      if (!context.dev) return config

      config.module.rules.push({
        test: /\.[jt]sx?$/,
        exclude: /[/\\](node_modules|\.next)[/\\]/,
        enforce: 'pre',
        loader: require.resolve('./next-loader.cjs'),
        options: { repoRoot },
      })
      if (!context.isServer) {
        const original = config.entry
        const bridge = require.resolve('./extension/bridge.js')
        config.entry = async () => {
          const entries = typeof original === 'function' ? await original() : original
          const result = { ...entries }
          // Next merges main.js into the Pages Router entry. App Router uses main-app.
          for (const name of ['main.js', 'main-app']) {
            if (entries[name]) result[name] = [].concat(entries[name], bridge)
          }
          return result
        }
      }
      return config
    },
  }
}
