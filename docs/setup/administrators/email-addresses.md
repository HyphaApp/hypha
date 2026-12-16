# Email addresses

Hypha stores email addresses in ASCII and finds accounts by address regardless of case. An address with a non-ASCII domain, like `kalle@sjöboda.se`, is stored in its punycode form, `kalle@xn--sjboda-xxa.se`. Addresses with a non-ASCII local part (before the `@`) are not accepted, because they can be lookalikes of other addresses.

Older installs may have addresses stored before these rules applied. Lookups never find them, so the account can't log in and a new account may be created for the same person. Run this after upgrading to find them:

```shell
python3 manage.py check_email_addresses
```

It changes nothing. It reports:

* **Non-ASCII email addresses**, on accounts, pending signups and co-applicant invites. Change a non-ASCII domain to the punycode form shown, and change or remove the rest.
* **Email addresses with surrounding whitespace.** Remove the whitespace.
* **Accounts whose email addresses only differ in case.** Merge them, or change or deactivate the stale one. An account can be edited in the Wagtail admin without changing its address.

Run it again until it reports that no email addresses need attention.
