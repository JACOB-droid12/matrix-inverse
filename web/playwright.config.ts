import {defineConfig} from '@playwright/test';
export default defineConfig({
 testDir:'./e2e',fullyParallel:false,workers:1,timeout:45000,
 expect:{timeout:10000},
 outputDir:'../output/playwright/inverse-motion',
 reporter:[['list'],['json',{outputFile:'../output/playwright/inverse-motion-results.json'}]],
 use:{baseURL:'http://127.0.0.1:8877',viewport:{width:1440,height:1000},trace:'retain-on-failure',screenshot:'only-on-failure'},
 webServer:{command:'..\\..\\work\\venv\\Scripts\\python.exe -m uvicorn web_api.app:app --host 127.0.0.1 --port 8877',cwd:'..',url:'http://127.0.0.1:8877/inverse',reuseExistingServer:false,timeout:30000},
});
