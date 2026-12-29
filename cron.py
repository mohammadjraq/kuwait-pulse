"""Railway cron job, hourly: ask the backend to run the Google search agent, then exit.

The database lives on the backend's volume, so the work happens there. Needs BACKEND_URL and AGENT_TOKEN.
"""
import os, sys, time, urllib.request


def main(sleep=time.sleep):
    url = os.environ['BACKEND_URL'].rstrip('/') + '/api/agent/run'
    request = urllib.request.Request(url, method='POST', headers={'Authorization': 'Bearer ' + os.environ['AGENT_TOKEN']})
    for n in range(6):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                print('Search run requested:', response.status, flush=True)
                return 0
        except Exception as exc:  # the backend may be redeploying
            print(f'Attempt {n + 1} failed: {type(exc).__name__} {getattr(exc, "code", "")}', flush=True)
            if n < 5:
                sleep(30)
    return 1


if __name__ == '__main__':
    sys.exit(main())
