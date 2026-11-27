import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
export default defineConfig({plugins:[react()],build:{assetsInlineLimit:0,rolldownOptions:{output:{codeSplitting:{groups:[{name:'math-typesetting',test:/node_modules[\\/]katex[\\/]/},{name:'motion',test:/node_modules[\\/](gsap|@gsap)[\\/]/},{name:'react-runtime',test:/node_modules[\\/](react|react-dom|scheduler)[\\/]/}]}}}},server:{proxy:{'/api':'http://127.0.0.1:8765'}}});
