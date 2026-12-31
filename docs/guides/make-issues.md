# Make issues from phlo

Some problems take more than a morning to solve, and some requests are for something new. That work belongs with the rest of your team's work, in GitHub or Jira. Add a small package, and people can make an issue there from Observatory. phlo links each problem to its issue.

You need [Observatory](set-up-observatory-locally.md) and an account in GitHub or Jira. Making issues works on every stack.

## Connect GitHub

1. Add the package:

   ```bash
   uv run phlo services add github
   ```

2. In GitHub, make a [fine-grained token](https://github.com/settings/personal-access-tokens/new). Choose the repositories that issues may go to, and give the token the permission **Issues: Read and write**. It needs no other permission.
3. Store the token:

   ```bash
   uv run phlo secrets set GITHUB_ISSUES_TOKEN
   ```

People can now choose from the repositories that the token reaches. If your project is in one of them, that one is first in the list. To offer fewer repositories, list the ones you want in `phlo.yaml`:

```yaml
env:
  GITHUB_ISSUES_REPOSITORIES: acme/shop-data,acme/website
```

For GitHub Enterprise, also set `GITHUB_ISSUES_API_URL` there, such as `https://github.example.com/api/v3`.

## Connect Jira

1. Add the package:

   ```bash
   uv run phlo services add jira
   ```

2. In `phlo.yaml`, say where your Jira is and which account makes the issues:

   ```yaml
   env:
     JIRA_URL: https://acme.atlassian.net
     JIRA_EMAIL: phlo@acme.example
   ```

   For Jira Data Center, leave out `JIRA_EMAIL`.

3. Make an [API token](https://id.atlassian.com/manage-profile/security/api-tokens) for that account. On Jira Data Center, make a personal access token in your profile.
4. Store the token:

   ```bash
   uv run phlo secrets set JIRA_API_TOKEN
   ```

People can choose from the projects that the account can see. To offer fewer projects, set `JIRA_PROJECTS` to their keys, such as `DATA,WEB`. phlo makes issues of the type `Task`. To use another type, set `JIRA_ISSUE_TYPE`.

## If phlo runs in containers

Run `uv run phlo services start` after you change a package, a secret or a setting. Containers see the change only after that.

## Make an issue from a problem

1. On **Home**, choose the problem, and then **Create issue**.
2. Choose where the issue goes.
3. Read the title and the text, and change anything you want. phlo fills in what it knows: the table, what is failing and since when. It never adds rows of data. If your project uses [Flo, the AI helper](ask-flo.md), it writes the text instead, using the problem, its notes and what it found.
4. Choose **Create issue**.

The problem now shows a link to the issue, so that nobody makes a second one. phlo does not close an issue that you made when the problem is over, and closing the issue does not end the problem.

Everyone who can read the repository or the Jira project can read the issue, even people who can't open phlo. In a public repository, table names and error messages can show more than you want.

## Let phlo make the issue

phlo can also make an issue by itself when nobody takes a problem, and close it when the problem is over. Both are off until you turn them on:

```bash
uv run phlo upkeep set make-issues --in github:acme/shop-data --after 24h
uv run phlo upkeep set close-issues
```

For Jira, name the project: `--in jira:DATA`. To close an issue there, phlo moves it to the first finished state that the project in Jira offers. The account needs permission to do that and to add comments.

Such an issue names tables and times, and has no error text. For the limits, see [Let phlo act on problems](upkeep.md#let-phlo-act-on-problems).

## Ask for something new

People often need a column, a table or a report that isn't there yet. They can ask for it in the place where they see that it is missing:

1. Open the table and choose **Report or ask**.
2. Choose **I need something new**.
3. Say what you need. You can also say what it is for.
4. Choose where the issue goes, then **Create issue**.

phlo adds the name of the table to the issue, and gives you a link so that you can follow the issue. Anyone who can read the table can ask. The issue comes from the account that the token belongs to, so write your name in the issue if you want people to reply to you.

A request is not a problem, so it does not show on Home.

## From a program or an agent

`GET /api/v1/issue-trackers` lists the connected trackers. `POST /api/v1/problems/{problem_id}/issue` makes an issue from a problem, and `POST /api/v1/issues` makes one for something new. See the [API reference](../reference/http-api.md). An agent that uses [phlo's MCP server](let-agents-ask.md) can prepare an issue. A person always confirms the issue, because other people can read it.

## Another tracker

A package can connect any other tracker. See [issue trackers](../reference/plugin-api.md) in the plugin API.

## Related

- [Keep track of a problem](keep-track-of-a-problem.md)
- [See what phlo does by itself](upkeep.md)
- [Manage secrets](manage-secrets.md)
