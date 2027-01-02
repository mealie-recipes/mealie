# OpenID Connect (OIDC) Authentication

:octicons-tag-24: v2.0.0

!!! note
    Breaking changes to OIDC Authentication were introduced with Mealie v2. Please see the below for [migration steps](#migration-from-mealie-v1x).

    Looking instead for the docs for Mealie :octicons-tag-24: v1.x? [Click here](./oidc.md)

Mealie supports 3rd party authentication via [OpenID Connect (OIDC)](https://openid.net/connect/), an identity layer built on top of OAuth2. OIDC is supported by many Identity Providers (IdP), including:

- [Authentik](https://integrations.goauthentik.io/documentation/mealie/)
- [Authelia](https://www.authelia.com/integration/openid-connect/mealie/)
- [Keycloak](https://www.keycloak.org/docs/latest/securing_apps/#_oidc)
- [Okta](https://www.okta.com/openid-connect/)

## Account Linking

Signing in with OAuth will automatically find your account in Mealie and link to it. If a user does not exist in Mealie, then one will be created (if enabled), but will be unable to log in with any other authentication method. An admin can configure another authentication method for such a user.

If a user previously accessed Mealie via credentials and you want to no longer allow users to log in with `LDAP` or `Mealie` credentials, then you can set the user's *Authentication Method* to `OIDC`. Conversely, if a user's auth method is not `OIDC`, then they can still log in with whatever their auth method is as well as OIDC.

On the first OIDC login, Mealie finds the account with the claim in `OIDC_USER_CLAIM` (`email` by default) and stores the `sub` claim of your IdP on it. Later logins use the `sub` claim first, so a user keeps their account when their email or username changes in the IdP. If `OIDC_USER_CLAIM` is `email`, Mealie also updates the email on the account.

!!! note
    Each user must log in once with their current email or username before you change it in the IdP. If it already changed, set the same value on the user in Mealie, and the next login links the account.

### Email Verification

:octicons-tag-24: v3.21.0

!!! warning "Breaking change in v3.21.0"
    Mealie now requires your IdP to assert that the user's email address is verified. If your IdP does not emit the `email_verified` claim, logins will fail until you either configure the claim or set `OIDC_REQUIRES_EMAIL_VERIFICATION=false`.

Because Mealie links an OIDC login to an existing account by matching on a claim (`OIDC_USER_CLAIM`, `email` by default), an IdP that lets a user self-assert an arbitrary, unverified email address would allow that user to log into someone else's Mealie account simply by claiming their email. To prevent this, Mealie requires the `email_verified` claim to be present and `true` before authenticating.

Most identity providers (Authentik, Authelia, Keycloak, Google, Entra ID, ...) emit this claim as part of the `email` scope, and require no changes. Microsoft Entra ID does not emit it for personal Microsoft accounts. If a login is rejected for this reason, the following is written to the server logs:

    [OIDC] email_verified claim is missing or false; refusing to authenticate

If your IdP cannot emit the claim, you can opt out by setting `OIDC_REQUIRES_EMAIL_VERIFICATION` to `false`. Only do this if you trust your IdP to not allow users to set an arbitrary email address on their own.

## Provider Setup

Before you can start using OIDC Authentication, you must first configure a new client application in your identity provider. Your identity provider must support the OAuth **Authorization Code flow with PKCE**. The steps will vary by provider, but generally, the steps are as follows.

1. Create a new client application
    - The Provider type should be OIDC or OAuth2
    - The Grant type should be `Authorization Code`
    - The Client type should be `confidential` (you should have a **Client Secret**)

2. Configure redirect URI

    The redirect URI(s) that are needed:

    1. `http(s)://DOMAIN:PORT/login`
        1. If you [log out of your IdP along with Mealie](#logging-out), your IdP must also allow this URI after logout.
           Some IdPs, such as Keycloak, list it separately as a post logout redirect URI.

    The redirect URI(s) should include any URL that Mealie is accessible from. Some examples include

        http://localhost:9091/login
        https://mealie.example.com/login

    If you are hosting Mealie behind a reverse proxy (nginx, Caddy, ...) to terminate TLS, make sure to start Mealie's Gunicorn server
    with `--forwarded-allow-ips=<ip-of-proxy>`, otherwise the `X-Forwarded-*` headers will be ignored and the generated OIDC redirect
    URI will use the wrong scheme (http instead of https). This will lead to authentication errors with strict OIDC providers.

3. Configure allowed scopes

    The scopes required are `openid profile email`

    The `email` scope is also what grants the `email_verified` claim required for [email verification](#email-verification)

    If you plan to use the [groups](#groups) to configure access within Mealie, you will need to also add the scope defined by the `OIDC_GROUPS_CLAIM` environment variable. The default claim is `groups`

## Mealie Setup

Take the client id and your discovery URL and update your environment variables to include the required OIDC variables described in [Installation - Backend Configuration](../installation/backend-config.md#openid-connect-oidc).

You might also want to set ALLOW_PASSWORD_LOGIN to false, to hide the username+password inputs, if you want to allow logins only via OIDC.

### Groups

There are two (optional) [environment variables](../installation/backend-config.md#openid-connect-oidc) that can control which of the users in your IdP can log in to Mealie and what permissions they will have. Keep in mind that these groups **do not necessarily correspond to groups in Mealie**. The groups claim is configurable via the `OIDC_GROUPS_CLAIM` environment variable. The groups should be **defined in your IdP** and be returned in the configured claim value.

`OIDC_USER_GROUP`: Users must be a part of this group (within your IdP) to be able to log in.

`OIDC_ADMIN_GROUP`: Users that are in this group (within your IdP) will be made an **admin** in Mealie. Users in this group do not need to be in the `OIDC_USER_GROUP`

On a fresh install with `OIDC_ADMIN_GROUP` set and OIDC signup enabled, Mealie does not create the default admin account. The first user who logs in through the admin group becomes the admin.

### Profile images

If your IdP returns a `picture` claim, Mealie downloads that image on login and uses it as the user's avatar.

The image is only re-downloaded when the claim's value changes, so repeat logins cost nothing.

The claim's value is treated as untrusted input, because many IdPs let users edit their own profile — without that care, any user could point Mealie at an internal address. The rules are:

- **On your provider's own host** (the host in `OIDC_CONFIGURATION_URL`): fetched as-is, including over plain HTTP and on a private address. This is what a self-hosted IdP on your LAN needs, and it reaches nothing Mealie doesn't already contact on every login.
- **On any other host**: the URL must use HTTPS and must resolve to a public address.

Redirects are followed, but every hop is checked against the same rules before it is requested — so a URL that passes cannot hand Mealie off to a host that would not. Either way the download is size-capped. An image that fails any check is skipped silently — it never blocks the login.

### Logging out

By default, logging out of Mealie ends only the Mealie session.
Your IdP's session stays open, so the next OIDC login skips the IdP's login page and signs the same person straight back in.

Set `OIDC_SIGNOUT_ENABLED` to `true` to end both.
When a user who signed in through OIDC logs out,
Mealie sends them to your IdP's `end_session_endpoint` ([RP-Initiated Logout](https://openid.net/specs/openid-connect-rpinitiated-1_0.html)),
which ends the IdP's session and sends them back to Mealie's `/login`.
With `OIDC_AUTO_REDIRECT`, that goes on to your IdP's login page, which now asks for their credentials;
otherwise they see Mealie's login page.
Your IdP must advertise an `end_session_endpoint` and allow `/login` as a post logout redirect URI (see [Provider Setup](#provider-setup)).
Users who were already signed in when you turned it on aren't sent to the IdP until they next log in through OIDC.

## Native and mobile clients

Native apps (mobile or desktop) authenticate using the **system browser** instead of an embedded WebView. This is required for **passkey-only** providers such as [Pocket ID](https://pocket-id.org), because WebAuthn/passkeys do not work inside embedded WebViews.

Unlike the web flow, a native client performs its own [PKCE](https://oauth.net/2/pkce/) authorization request, captures the authorization code at an app-controlled redirect URI, and then has Mealie exchange it. No browser session cookie is involved, so the exchange works from a native HTTP client.

These endpoints are available automatically whenever OIDC is configured — there is no separate flag to enable them:

- `GET /api/auth/oauth/native/config` — returns the `authorization_endpoint`, `client_id`, and `scope` the client needs to build its own authorization request.
- `POST /api/auth/oauth/native/token` — exchanges `{ code, code_verifier, redirect_uri, nonce? }` for a Mealie access token.

The native flow reuses your existing **confidential** OIDC client and `OIDC_CLIENT_SECRET` — the same setup as the web flow. The only additional step is in your identity provider: **register the native client's redirect URI** (a custom scheme such as `app-scheme://oauth/callback`, supplied by the app) on the same OIDC client. The provider validates this redirect URI, so it is the access control for native logins — no Mealie-side configuration is required.

### Public native clients (Google, Microsoft)

Some providers do not allow custom-scheme or loopback redirect URIs on a confidential web client, and instead require a separate native application registration that has no client secret and relies on PKCE. For those providers, register a second client for the mobile app, set `OIDC_NATIVE_CLIENT_ID` to its client ID, and set `OIDC_NATIVE_CONFIDENTIAL=false`. Mealie then omits the client secret when exchanging the code for native logins, while the web login keeps using `OIDC_CLIENT_ID` and `OIDC_CLIENT_SECRET`. Self-hosted providers such as Authentik and Pocket ID can keep using the single web client, so these settings are not needed there.

**Google**

- Keep your existing Google OAuth client of type "Web application" as `OIDC_CLIENT_ID` and `OIDC_CLIENT_SECRET` for the web login.
- Create a second OAuth client of type "iOS" using the mobile app's bundle ID. It has no client secret. Set its client ID as `OIDC_NATIVE_CLIENT_ID` and set `OIDC_NATIVE_CONFIDENTIAL=false`.
- Google iOS clients have no redirect URI field. Google only accepts custom-scheme redirect URIs that contain a period, such as the app's bundle ID (`com.example.app:/oauth/callback`), so the app must use a redirect URI in that form for Google.
- Set `OIDC_CONFIGURATION_URL=https://accounts.google.com/.well-known/openid-configuration`.

**Microsoft Entra ID**

- Use a single app registration for both web and native logins: set the same Application (client) ID as both `OIDC_CLIENT_ID` and `OIDC_NATIVE_CLIENT_ID`, the client secret value as `OIDC_CLIENT_SECRET`, and `OIDC_NATIVE_CONFIDENTIAL=false`.
- Under Authentication, add the "Web" platform with your Mealie login redirect URI (`https://mealie.example.com/login`), and add the "Mobile and desktop applications" platform with the redirect URI supplied by the app as a custom redirect URI.
- Under Authentication, set "Allow public client flows" to Yes.
- Under Token configuration, add the `email` optional claim to the ID token (accept the prompt to turn on the Microsoft Graph email permission).
- Use the discovery URL for your tenant: `https://login.microsoftonline.com/<tenant>/v2.0/.well-known/openid-configuration`, where `<tenant>` is your Directory (tenant) ID, or `consumers` for personal Microsoft accounts.
- Personal Microsoft accounts do not include the `email_verified` claim, so logins are rejected until `OIDC_REQUIRES_EMAIL_VERIFICATION=false` is set. See [Email Verification](#email-verification).

## Examples

Example configurations for several Identity Providers have been provided by the Community in the [GitHub Discussions](https://github.com/mealie-recipes/mealie/discussions/categories/oauth-provider-example).

If you don't see your provider and have successfully set it up, please consider [creating your own example](https://github.com/mealie-recipes/mealie/discussions/new?category=oauth-provider-example) so that others can have a smoother setup.

## Migration from Mealie v1.x

**High level changes**

- A Client Secret is now required
- CORS is no longer a requirement since all authentication happens server-side
- A user will be successfully authenticated if they are part of *either* `OIDC_USER_GROUP` or `OIDC_ADMIN_GROUP`. Admins no longer need to be part of both groups
- ID Token signing algorithm is now inferred using the `id_token_signing_alg_values_supported` metadata from the discovery URL

### Changes in your IdP

**Required**

- You must change the Mealie client in your IdP to be **confidential**. The option is different for every provider, but you need to obtain a **client secret**.

**Optional**

- You may now also remove the `OIDC_USER_GROUP` from your admin users if you so desire. Users within the `OIDC_ADMIN_GROUP` will now be able to successfully authenticate with only that group.
- You may remove any CORS configuration. i.e. configured origins

### Changes in Mealie

**Required**

- After obtaining the **client secret** from your IdP, you must add it to Mealie using the `OIDC_CLIENT_SECRET` environment variable or via [docker secrets](../installation/backend-config.md#docker-secrets). This secret will not be logged on startup.

**Optional**

- Remove `OIDC_SIGNING_ALGORITHM` from your environment. It will no longer have any effect.
