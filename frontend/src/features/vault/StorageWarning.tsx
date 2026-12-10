import { useQuery } from '@tanstack/react-query'

import { vaultApi } from '@/api'
import { Alert } from '@/components/ui'
import { queryKeys } from '@/lib/query-client'

import { fileSize } from './file-size'

const WARN_AT = 0.9

/**
 * Tells the customer their document storage is nearly or fully used, before an
 * upload is refused. Says nothing on an unlimited plan or if usage can't be read.
 */
export function StorageWarning() {
  const { data } = useQuery({
    queryKey: queryKeys.vaultUsage,
    queryFn: vaultApi.usage,
    retry: false,
  })

  if (!data || data.limit_bytes === null || data.limit_bytes <= 0) return null

  const share = data.total_bytes / data.limit_bytes
  if (share < WARN_AT) return null

  const used = `${fileSize(data.total_bytes)} of ${fileSize(data.limit_bytes)}`

  if (share >= 1) {
    return (
      <Alert tone="danger" title="Your document storage is full">
        You have used {used}. New uploads will be refused until you delete some files or contact RentFlow
        about extra storage.
      </Alert>
    )
  }

  return (
    <Alert tone="warn" title="Your document storage is almost full">
      You have used {Math.floor(share * 100)}% ({used}). Delete files you no longer need, or contact RentFlow
      about extra storage.
    </Alert>
  )
}
