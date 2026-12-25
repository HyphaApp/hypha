# Email addresses

Hypha stores email addresses in ASCII and finds accounts by address regardless of case. An address with a non-ASCII domain, like `kalle@sjöboda.se`, is stored in its punycode form, `kalle@xn--sjboda-xxa.se`. Addresses with a non-ASCII local part (before the `@`) are not accepted, because they can be lookalikes of other addresses. Users can change only the case of their own address on their account page without confirming it, since it is the same address.

Older installs may have addresses stored before these rules applied. Lookups never find them, so the account can't log in with it and a new account may be created for the same person.

Upgrading converts the non-ASCII domains of accounts to punycode. It skips, and prints the ids of, accounts that need a decision:

* The address has a non-ASCII local part, or a domain without a valid punycode form.
* Another account has the same address.
* Mail may have gone to another domain than the punycode form. Depending on the mail backend and its version, mail to `straße.de` went to either `strasse.de` or `xn--strae-oqa.de`, the punycode form. They may have different owners, so check with the user which one is theirs. Only a few characters, like `ß`, are affected.

Change the address of those accounts in the Wagtail admin. Don't delete the account, its submissions could be deleted with it.
