// CloudFront Function (viewer-request) for the frontend behavior only.
// A request for a path whose last segment has no file extension is a single-page-app
// route such as /p/ada or /builder: serve /index.html and let the app route it.
// Files such as /assets/index-abc123.js are passed through, so a missing file is still
// a real 404 (S3 answers 403 for a missing key in a private bucket).
function handler(event) {
  var request = event.request;
  var lastSegment = request.uri.split('/').pop();
  if (lastSegment.indexOf('.') === -1) {
    request.uri = '/index.html';
  }
  return request;
}
