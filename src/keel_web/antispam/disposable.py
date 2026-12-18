"""Throwaway email providers refused by :func:`keel_web.antispam.check_email_provider`.

Not exhaustive: the providers spam most often arrives from. A host adds its own
through ``KEEL_WEB["antispam"]["extra_disposable_domains"]``.
"""

DISPOSABLE_DOMAINS = frozenset(
    {
        "0-mail.com", "0clickemail.com", "10minutemail.com", "10minutemail.net",
        "20minutemail.com", "33mail.com", "3dmail.com", "4warding.com",
        "60minutemail.com", "anonbox.net", "anonymbox.com", "armyspy.com",
        "bccto.me", "binkmail.com", "bobmail.info", "bugmenot.com",
        "burnermail.io", "byom.de", "cuvox.de", "dayrep.com",
        "deadaddress.com", "discard.email", "discardmail.com", "disposable.com",
        "disposableinbox.com", "dispostable.com", "dropmail.me", "e4ward.com",
        "emailondeck.com", "emailtemporanea.com", "emailtemporario.com.br",
        "fakeinbox.com", "fakemailgenerator.com", "fakemail.net",
        "fastmailbox.net", "filzmail.com", "fleckens.hu", "getairmail.com",
        "getnada.com", "grr.la", "guerrillamail.biz", "guerrillamail.com",
        "guerrillamail.de", "guerrillamail.info", "guerrillamail.net",
        "guerrillamail.org", "guerrillamailblock.com", "harakirimail.com",
        "incognitomail.org", "inboxbear.com", "inboxkitten.com", "jetable.org",
        "kasmail.com", "klzlk.com", "mailcatch.com", "maildrop.cc",
        "maileater.com", "mailexpire.com", "mailforspam.com", "mailinator.com",
        "mailinator.net", "mailnesia.com", "mailnull.com", "mailsac.com",
        "mailtemp.info", "mailtothis.com", "moakt.com", "mohmal.com",
        "mt2015.com", "mytrashmail.com", "no-spam.ws", "nowmymail.com",
        "objectmail.com", "obobbo.com", "onewaymail.com", "owlymail.com",
        "pokemail.net", "rcpt.at", "rhyta.com", "sharklasers.com",
        "shieldemail.com", "shitmail.me", "smellfear.com", "spam4.me",
        "spamavert.com", "spambox.us", "spamfree24.org", "spamgourmet.com",
        "spamhole.com", "spaml.de", "tempemail.com", "tempemail.net",
        "tempinbox.com", "tempmail.com", "tempmail.net", "tempmailo.com",
        "temp-mail.io", "temp-mail.org", "tempr.email", "throwawaymail.com",
        "tmail.ws", "tmailinator.com", "trashmail.com", "trashmail.de",
        "trashmail.me", "trashmail.net", "trbvm.com", "tyldd.com",
        "wegwerfmail.de", "wegwerfmail.net", "yopmail.com", "yopmail.fr",
        "yopmail.net", "zetmail.com",
    }
)
