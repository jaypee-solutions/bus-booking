import { cva, type VariantProps } from 'class-variance-authority'
import type { ComponentProps } from 'react'

// Adapted from shadcn/ui's new-york Button for native controls and touch targets.
const buttonVariants = cva(
  'inline-flex min-h-12 cursor-pointer items-center justify-center gap-2 rounded-xl px-5 py-3 font-semibold transition-colors aria-disabled:cursor-progress aria-disabled:bg-muted',
  {
    variants: {
      variant: {
        default: 'bg-primary text-primary-foreground hover:bg-foreground',
        outline: 'border border-primary bg-card text-primary hover:bg-accent',
      },
    },
    defaultVariants: { variant: 'default' },
  },
)

export function Button({
  variant,
  className,
  ...props
}: ComponentProps<'button'> & VariantProps<typeof buttonVariants>) {
  return (
    <button
      type="button"
      data-slot="button"
      className={buttonVariants({ variant, className })}
      {...props}
    />
  )
}
