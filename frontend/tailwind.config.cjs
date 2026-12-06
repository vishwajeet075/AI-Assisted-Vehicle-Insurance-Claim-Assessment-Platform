module.exports = {
  content: ['./src/**/*.{html,ts}'],
  corePlugins: {
    preflight: false
  },
  theme: {
    extend: {
      colors: {
        forest: '#132d2b',
        jade: '#34745f',
        sand: '#d3a75d',
        mist: '#f5f7f5'
      }
    }
  },
  plugins: []
};
