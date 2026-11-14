import contract from '../../../packages/contracts/health.json' with { type: 'json' };

export async function checkHealth(request, signal) {
  const response = await request(contract.path, { method: contract.method, signal });
  if (response.status !== contract.status) throw new Error('Health request failed');

  const body = await response.json();
  if (body?.status !== contract.body.status) throw new Error('Invalid health response');
}
