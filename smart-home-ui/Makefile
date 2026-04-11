# Smart Home UI — shortcuts for the edit-deploy-observe loop.
#
# Targets:
#   make             — default: deploy + run on target
#   make deploy      — build + push without restarting
#   make run         — build + push + restart flutter-pi
#   make restart     — bounce flutter-pi on target (no rebuild)
#   make log         — tail /tmp/fpi.log on target (Ctrl-C to exit)
#   make debug       — build debug variant + run
#   make service     — install systemd auto-start unit (one-shot)
#   make sync        — push target-files/* (e.g. patched gt911-poll.py)
#                      and restart gt911-touch
#   make clean       — wipe local pull cache

.PHONY: run deploy restart log debug service sync clean tune-1 tune-2 tune-3 tune-4

run:
	bash tools/deploy.sh --run

deploy:
	bash tools/deploy.sh

restart:
	bash tools/restart.sh

log:
	bash tools/tail-log.sh

debug:
	bash tools/deploy.sh --debug --run

service:
	bash tools/install-service.sh

sync:
	bash tools/sync-target-files.sh

# Touch rotation tuning — try the 4 valid swap+mirror combos.
# After landing on the right one, edit target-files/usr-local-bin/gt911-poll.py
# and bake the SWAP_AXES / MIRROR_X / MIRROR_Y constants into source.
tune-1:
	bash tools/touch-rotation-tuner.sh True True False
tune-2:
	bash tools/touch-rotation-tuner.sh True False True
tune-3:
	bash tools/touch-rotation-tuner.sh True False False
tune-4:
	bash tools/touch-rotation-tuner.sh True True True

clean:
	rm -rf .deploy-cache

.DEFAULT_GOAL := run
