/** One password or key: who uses it, how old it is, and what can be done with it. */
import { Link } from '@tanstack/react-router'
import { CommandLine } from '@/components/activity/command-line'
import { SetupLink } from '@/components/ask/settings'
import { ByAdmins } from '@/components/host/ask-block'
import { Bullets } from '@/components/host/change-dialog'
import { Button, buttonVariants } from '@/components/ui/button'
import { FactStrip } from '@/components/ui/facts'
import { StateMark } from '@/components/ui/marks'
import { Notice } from '@/components/ui/notice'
import {
  Block,
  BlockPair,
  Line,
  Lines,
  PickHeader,
} from '@/components/ui/split'
import {
  OLD_DAYS,
  age,
  isForBackups,
  isOld,
  markFor,
  stepFor,
  whatSwappingDoes,
  whyNot,
} from '@/lib/secrets'
import { counted, sentence } from '@/lib/words'
import type { Steps } from '@/components/activity/cause'
import type { SecretAsk } from '@/components/host/secret-changes'
import type { Secret } from '@/lib/data/api/secrets'
import type { Env } from '@/lib/data/types'

export function SecretPane({
  env,
  secret,
  now,
  helperRuns,
  onAsk,
  ...steps
}: Steps & {
  env: Env
  secret: Secret
  now: string
  helperRuns: boolean
  onAsk: (ask: SecretAsk) => void
}) {
  const yours = secret.made_by === 'you'
  return (
    <>
      <PickHeader
        mark={<StateMark tone={markFor(secret, now)} />}
        title={secret.name}
        code
        {...steps}
        actions={
          <Actions
            env={env}
            secret={secret}
            helperRuns={helperRuns}
            onAsk={onAsk}
          />
        }
      >
        {secret.description
          ? `${sentence(secret.description).replace(/\.$/, '')}.`
          : 'Someone here added it, or a tool that is gone left it.'}
      </PickHeader>
      <FactStrip
        items={[
          ['Last changed', secret.has_value ? age(secret, now) : 'Never'],
          ['Made by', yours ? 'Not by phlo' : 'phlo'],
          ['Read by', counted(secret.used_by.length, 'service')],
          [
            'A new one',
            yours
              ? 'You paste it here'
              : secret.swap === 'yes'
                ? 'phlo makes it'
                : 'Not now',
          ],
        ]}
      />
      {isOld(secret, now) && secret.swap === 'yes' ? (
        <Notice tone="warn" strip>
          It is older than {OLD_DAYS} days. Swap it, so that an old copy of it
          is worth nothing.
        </Notice>
      ) : null}
      {yours ? <Yours secret={secret} /> : <FromPhlo secret={secret} />}
      <BlockPair>
        <Block title="Who reads it">
          {secret.used_by.length ? (
            <Lines label="Who reads it">
              {secret.used_by.map((service) => (
                <Line key={service}>
                  <Link
                    to="/services"
                    search={{ env, pick: service }}
                    className="hover:underline"
                  >
                    {service}
                  </Link>
                </Line>
              ))}
            </Lines>
          ) : (
            <p className="m-0 text-text-2">
              {isForBackups(secret)
                ? 'Only the lakehouse’s computer, when it sends a backup away.'
                : 'No service.'}
            </p>
          )}
        </Block>
        {secret.has_value ? (
          <Block title="To see it">
            <p className="m-0 mb-2 text-text-2">
              Only the lakehouse’s own computer can show the value:
            </p>
            <CommandLine command={`phlo secrets get ${secret.name}`} />
          </Block>
        ) : null}
      </BlockPair>
      {secret.swap === 'yes' ? (
        <ByAdmins
          command={`phlo secrets rotate ${secret.name}`}
          helperRuns={helperRuns}
          onRun={() => onAsk({ what: 'swap', secrets: [secret] })}
        />
      ) : null}
    </>
  )
}

function Actions({
  env,
  secret,
  helperRuns,
  onAsk,
}: {
  env: Env
  secret: Secret
  helperRuns: boolean
  onAsk: (ask: SecretAsk) => void
}) {
  if (isForBackups(secret))
    return (
      <Link
        to="/backups"
        search={{ env }}
        className={buttonVariants({ variant: 'outline' })}
      >
        Change it in Backups
      </Link>
    )
  const step = stepFor(secret)
  if (step)
    return (
      <>
        <Button
          variant="ghost"
          disabled={!helperRuns || !secret.has_value}
          onClick={() => onAsk({ what: 'remove', secret })}
        >
          Remove
        </Button>
        <SetupLink
          env={env}
          step={step}
          className={buttonVariants({ variant: 'outline' })}
        >
          {step === 'chat' ? 'Set up the chat' : 'Set up Ask phlo'}
        </SetupLink>
      </>
    )
  if (secret.made_by === 'phlo')
    return (
      <Button
        variant="outline"
        disabled={!helperRuns || secret.swap === 'no'}
        onClick={() => onAsk({ what: 'swap', secrets: [secret] })}
      >
        Swap it
      </Button>
    )
  return (
    <>
      {secret.has_value ? (
        <Button
          variant="ghost"
          disabled={!helperRuns}
          onClick={() => onAsk({ what: 'remove', secret })}
        >
          Remove
        </Button>
      ) : null}
      <Button
        variant="outline"
        disabled={!helperRuns}
        onClick={() => onAsk({ what: 'fill', secret })}
      >
        {secret.has_value ? 'Change it' : 'Fill it in'}
      </Button>
    </>
  )
}

function FromPhlo({ secret }: { secret: Secret }) {
  const why = secret.swap === 'no' ? whyNot(secret) : null
  return why ? (
    <Notice tone={secret.waits_for.length ? 'warn' : 'info'} strip>
      {sentence(why)}
      {/[.!]$/.test(why) ? '' : '.'}
    </Notice>
  ) : (
    <Block title="What swapping it does">
      <Bullets points={whatSwappingDoes([secret])} />
    </Block>
  )
}

function Yours({ secret }: { secret: Secret }) {
  if (isForBackups(secret)) return null
  if (stepFor(secret))
    return (
      <Notice strip>
        A key alone does nothing. “
        {stepFor(secret) === 'chat' ? 'Set up the chat' : 'Set up Ask phlo'}”
        asks who it is from, tries it and lets you choose one of its models.
      </Notice>
    )
  return secret.has_value ? (
    <Block title="To change it">
      <ol className="m-0 flex list-decimal flex-col gap-1 pl-4">
        <li>Make a new one where you got this one.</li>
        <li>
          Press “Change it” and paste it. What reads it restarts, and gets the
          old one back if it does not start.
        </li>
        <li>Cancel the old one where you got it.</li>
      </ol>
    </Block>
  ) : (
    <Notice strip>
      Nobody filled this in. You only need it if you use what it is for.
    </Notice>
  )
}
