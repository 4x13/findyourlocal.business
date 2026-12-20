// Read-only access to the CloudKit public database.
// Create the API token in CloudKit Console: container iCloud.com.asheriogroupllc.LocalBusinesses
// → Tokens & Keys → API Tokens → new token, sign-in callback "postMessage", allowed origin your domain.
// The token only reads public data, so it is safe in a web page.
window.LOCAL_BUSINESSES_CONFIG = {
  containerIdentifier: 'iCloud.com.asheriogroupllc.LocalBusinesses',
  apiToken: 'PASTE_CLOUDKIT_API_TOKEN_HERE',
  // Switch to 'production' once the schema is deployed to production and the apps ship.
  environment: 'development',
  maxZipCodes: 10,
  feedLimit: 200,
};
