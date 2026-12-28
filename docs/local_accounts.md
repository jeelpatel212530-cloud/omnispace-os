# Signing in without Google

For an institution's own server that has no internet, or whose people have no Google accounts. A shared server never offers it.

1. In the settings of the server (`.env.onprem`, or `.env` of the own-cloud setup):

       LOCAL_ACCOUNTS=true
       ADMIN_EMAILS=the.admin@your-institution
       FIRST_ADMIN_CODE=a random text of at least 12 characters

   `openssl rand -hex 12` makes a good code. Start the app again.
2. The admin opens the page, presses "I have a code", enters the address, that code and a password of their own.
   From then on `FIRST_ADMIN_CODE` does nothing any more, and it can be taken out of the settings.
3. For everybody else the admin invites the address under People and presses "Code" next to the name. The code is shown once,
   works for three days, and is given to the person personally. With it they choose their own password.

Somebody forgot the password: press "Code" again. Choosing the new one signs them out everywhere else.
The only admin forgot it: another person with access to the server has to help, so appoint a second admin early.

What protects it: only scrypt hashes are saved, and an unknown address gets the same answer as a wrong password, after the same
time. Eight wrong tries from one sender make that sender wait 15 minutes, not the person whose address it is. After forty wrong
tries from many senders, only browsers that have signed in with this address before are let in, or somebody with a new code.
Every wrong try is in "Who changed what" with the network address it came from, and the office sees in the news when a pause
begins. The count is kept in the database, so a new start does not clear it. There is no second factor yet, so
the server should only be reachable in the institution's own network, or only for people who need it.
