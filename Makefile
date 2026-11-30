# Convergent: Local File Converter Utility
# Owner: Kaiwen Du
# License: Apache License 2.0

# Configuration
PYTHON = python3
SCRIPT = convergent.py

.PHONY: start init update check shortcut quick-action mcp-setup mcp-config cache cache-clear test reset uninstall help

start: ## Run the converter
	$(PYTHON) $(SCRIPT) $(ARGS)

init: ## Install core Python packages
	$(PYTHON) -m pip install -r requirements.txt

update: ## Update Convergent and Python packages
	@echo "Pulling latest updates..."
	git pull
	@echo "Syncing Python dependencies..."
	$(PYTHON) -m pip install -r requirements.txt
	@echo "Update complete!"

check: ## Check which conversion tools are installed
	@$(PYTHON) -m customs.check_deps

shortcut: ## Add or delete a desktop shortcut
	@$(PYTHON) -m customs.desktop_shortcut --repo "$(CURDIR)"

quick-action: ## Add or delete a Finder Quick Action (macOS)
	@if [ "$$(uname)" != "Darwin" ]; then \
		echo "Quick Actions are macOS only."; exit 1; \
	fi
	@$(PYTHON) customs/quick_action.py --repo "$(CURDIR)"

mcp-setup: ## Install optional MCP server support
	$(PYTHON) -m pip install -r requirements-mcp.txt

mcp-config: ## Print MCP config JSON for AI apps
	$(PYTHON) mcp_server/config_generator.py

cache: ## Show conversion cache size and stats
	@$(PYTHON) -c "from customs.cache import CacheManager; import json; cm=CacheManager(); print(json.dumps(cm.stats(), indent=2)); cm.close()"

cache-clear: ## Clear the conversion cache
	@$(PYTHON) -c "from customs.cache import clear_cache; removed=clear_cache(); print(f'Removed cache DBs: {removed}' if removed else 'No cache DB found.')"

test: ## Run the automated test suite
	$(PYTHON) -m unittest discover -s tests -v

reset: ## Reset to factory defaults and delete all local data
	@$(PYTHON) -m customs.reset $(if $(FORCE),--yes,)

uninstall: ## Uninstall Convergent data and show removal steps
	@$(PYTHON) -m customs.uninstall $(if $(FORCE),--yes,)

help: ## Show this help message
	@echo "\033[1mUsage:\033[0m make [target]"
	@echo ""
	@echo "\033[1mTargets:\033[0m"
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-13s\033[0m %s\n", $$1, $$2}'
	@echo ""
	@echo "\033[1mExample:\033[0m"
	@echo "  make start ARGS=\"--from JPG --to PNG\""
