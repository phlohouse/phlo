# Share a puddle through Tailscale

A puddle has no sign-in, and anyone who opens Observatory can do everything. That is why it only answers the computer that it runs on. With `phlo share on`, you can let other people in through [Tailscale](https://tailscale.com), and each of them has their own name and role.

Tailscale is a private network between the computers and phones that you add to it. Nothing is open to the internet. Tailscale knows who uses each device, so phlo does not ask anyone for a password.

This guide is for a project that runs without containers and has [Observatory](run-a-puddle-or-pond.md#add-observatory-to-a-puddle). If your stack runs in Docker, use [its own sign-in](secure-the-stack.md#sign-in-for-the-web-pages).

If the project runs [on a machine at Fly.io](run-a-puddle-on-fly.md#let-other-people-open-observatory), `phlo share on` shares the Observatory of that machine. Phlo installs Tailscale there, so you only need step 2 and step 4 below.

## Get ready

1. [Install Tailscale](https://tailscale.com/download) on the computer that runs the puddle, and sign in with `tailscale up`.
2. In Tailscale's admin console, open [DNS](https://login.tailscale.com/admin/dns) and turn on **MagicDNS** and **HTTPS Certificates**.
3. On Linux, allow your user to change what Tailscale serves:

   ```bash
   sudo tailscale set --operator=$USER
   ```

4. Ask the other people to install Tailscale and join your network.

Check [Tailscale's prices](https://tailscale.com/pricing) before you use it at work. The free plan is only for non-commercial use, by up to 6 people.

## Turn it on

Run this in the project's folder:

```bash
uv run phlo share on
```

The command tells you what it will do, and then asks you to confirm:

```text
This gives Observatory the address https://shop.tail1234.ts.net

- Only people in your Tailscale network can open it, and Tailscale says who they are.
- Administrator: ana@example.com (written to access/roles.yaml).
- Anyone without a role in access/roles.yaml gets no access.
- On this computer you use the same address, since localhost asks you to sign in too.
- Terminals and passwords in Observatory are off while it is shared.
- The name shop.tail1234.ts.net appears in the public list of HTTPS certificates.

Share it? [y/N]:
```

If the project does not have an administrator yet, the person who signed this computer in to Tailscale becomes the administrator. To choose someone else, add `--admin NAME`, using the name that they sign in to Tailscale with. You need to do this on a server that has a [tag](https://tailscale.com/kb/1068/tags) in Tailscale, because such a server does not belong to any person. If the project has an administrator already, `--admin` adds one.

The first visit to the address can take a few seconds, while Tailscale gets the certificate.

The address stays the same after a restart. If you also want phlo to start when the computer starts, run `uv run phlo services boot enable`.

## Let someone in

Someone who does not have a role yet sees a page that tells them so. The page also shows the name that you need to give a role to. Open **People and access** in Observatory and choose **Add someone**. You can also do this in a terminal:

```bash
uv run phlo authz sql 'GRANT ROLE viewer TO USER "ben@example.com"'
```

When they reload the page, they are in. [Roles and rules](../reference/auth-and-access.md#roles-and-rules) lists what each role may do. If you take a role or permission away, it is gone at once, even for someone who has the page open.

`phlo share status` shows the address, who has access, and when someone last used it.

## Turn it off

```bash
uv run phlo share off
```

This closes the address and signs everyone out. After that, Observatory only answers this computer again, without sign-in. The roles stay in `access/roles.yaml`, ready for next time.

## What to know

- **Only Observatory is shared.** The database and other tools, such as Superset, stay on the computer.
- **Terminals and passwords stay off** for everyone while it is shared, even on the computer itself. Use an ordinary terminal there instead.
- **Anyone who uses the computer itself gets in under the name of the person who signed it in to Tailscale.** Tailscale cannot tell the users of one computer apart. Only give an account on the computer to people that you would let in.
- **On a Mac**, another user of the same computer could pretend to be somebody else, because macOS does not tell phlo which program is asking. On Linux, phlo checks that it is Tailscale that is asking.
- **A sign-in lasts 12 hours**, and then renews by itself. Someone you remove from Tailscale can no longer reach the address.
- **Commands on the computer keep working** without a token, such as `phlo monitor` and [phlo's MCP server](../getting-started/coding-agents.md#connect-the-mcp-server).
- **Sharing belongs to this computer.** The setting is kept in `.phlo/sharing.json`, which is not in Git, so a copy of the project somewhere else is not shared.

## When it does not work

| You see | Do this |
| --- | --- |
| `Your Tailscale network has no HTTPS yet` | Turn on **HTTPS Certificates**, as in step 2 |
| `Tailscale does not let you change what it serves` | Run the command in step 3 |
| `Tailscale already serves something else on port 443` | Add `--https-port 8443`. Your address will then end in `:8443` |
| `.phlo/sharing.json is damaged` | Run `phlo share off`, and then `phlo share on` |
| `Tailscale does not say who you are` | The device has a tag, so it does not belong to a person. Open the page from your own device |
| `This project is not shared, and this computer's private address still leads to its Observatory` | The project came from a backup, its `.phlo` folder is new, or someone ran `tailscale serve` by hand. Run `phlo share on` or `phlo share off` |

If you started `tailscaled` yourself and gave it a different socket, add `--set socket=/path/to/tailscaled.sock` to `phlo share on`.

## Related

- [Put it on a server](../learn/put-it-on-a-server.md)
- [Sign-in and permissions](../reference/auth-and-access.md)
- [Secure the stack](secure-the-stack.md)
