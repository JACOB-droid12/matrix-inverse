if (document.getElementById('swagger-ui')) {
  SwaggerUIBundle({
    url: '/openapi.json',
    dom_id: '#swagger-ui',
    deepLinking: true,
    presets: [SwaggerUIBundle.presets.apis],
  });
} else {
  Redoc.init('/openapi.json', { disableGoogleFont: true }, document.getElementById('redoc'));
}
